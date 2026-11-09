"""A small headless-Chrome driver over the DevTools protocol, shared by the marketing build scripts.

Everything the campaign shows comes from these scripts, so it can be made again after the product changes:
`capture.py` (shots of the platform with synthetic data), `render.py` (post images and PDF carousels from HTML),
`record.py` (screen recordings to MP4). Needs Google Chrome and `pip install websockets`.
"""

from __future__ import annotations

import asyncio
import base64
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

API = "http://localhost:8010"
APP = "http://localhost:5174"


def dev_token(tenant: str = "sandbox", role: str = "operator", user: str = "demo") -> str:
    """A session in the synthetic sandbox (the dev API's /v1/dev/token; never a real organization)."""
    req = urllib.request.Request(f"{API}/v1/dev/token?user_id={user}&tenant_id={tenant}&role={role}", method="POST")
    return json.loads(urllib.request.urlopen(req).read())["access_token"]


class Browser:
    """One headless Chrome with one page; `await call(method, params)` sends a DevTools command."""

    def __init__(self, port: int = 9340) -> None:
        self.port = port
        self.n = 0
        self.ws = None
        self.events: list[dict] = []
        self.on_event = None  # a function given each event (record.py's screencast frames); else they are kept
        self.waiting: dict[int, asyncio.Future] = {}
        self.reader: asyncio.Task | None = None
        self.proc: subprocess.Popen | None = None
        self.viewport = (0, 0)
        self.profile = ""

    async def __aenter__(self) -> Browser:
        self.profile = profile = tempfile.mkdtemp(prefix="teriaq-mkt-")
        self.proc = subprocess.Popen(
            ["google-chrome", "--headless=new", f"--remote-debugging-port={self.port}", "--no-first-run",
             "--no-default-browser-check", "--hide-scrollbars", "--force-color-profile=srgb",
             f"--user-data-dir={profile}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json").read())
                break
            except OSError:
                time.sleep(0.2)
        url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
        self.ws = await websockets.connect(url, max_size=200_000_000)
        # one reader for the whole session: events (screencast frames) must be answered while the script sleeps
        self.reader = asyncio.create_task(self._read())
        for domain in ("Runtime", "Page"):
            await self.call(f"{domain}.enable")
        return self

    async def __aexit__(self, *exc) -> None:
        if self.reader is not None:
            self.reader.cancel()
        if self.ws is not None:
            await self.ws.close()
        if self.proc is not None:
            self.proc.terminate()
            self.proc.wait(10)
        if self.profile:
            shutil.rmtree(self.profile, ignore_errors=True)

    async def _read(self) -> None:
        async for raw in self.ws:
            msg = json.loads(raw)
            if "method" in msg:
                if self.on_event is not None:
                    self.on_event(msg)
                else:
                    self.events.append(msg)
            elif (future := self.waiting.pop(msg.get("id"), None)) is not None and not future.done():
                future.set_result(msg)

    async def call(self, method: str, params: dict | None = None) -> dict:
        self.n += 1
        mid = self.n
        future = asyncio.get_running_loop().create_future()
        self.waiting[mid] = future
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        msg = await asyncio.wait_for(future, 120)
        if "error" in msg:
            raise RuntimeError(f"{method}: {msg['error']}")
        return msg.get("result", {})

    async def size(self, width: int, height: int, scale: float = 1, dark: bool = False) -> None:
        self.viewport = (width, height)
        await self.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height,
                                                                "deviceScaleFactor": scale, "mobile": False})
        await self.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme",
                                                                     "value": "dark" if dark else "light"}]})

    async def js(self, expression: str, await_promise: bool = False):
        r = await self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True,
                                                 "awaitPromise": await_promise})
        return r.get("result", {}).get("value")

    async def go(self, url: str, wait: float = 1.5) -> None:
        await self.call("Page.navigate", {"url": url})
        await asyncio.sleep(wait)

    async def sign_in(self, lang: str, tenant: str = "sandbox", role: str = "operator") -> None:
        """Open the platform once and keep a sandbox session and the language in its storage."""
        await self.go(APP + "/", 1.0)
        session = json.dumps({"token": dev_token(tenant, role), "expires": int(time.time() * 1000) + 3_600_000})
        await self.js(f"localStorage.setItem('rcm.session', {json.dumps(session)}); localStorage.setItem('rcm.lang', '{lang}')")

    async def wait_for(self, expression: str, timeout: float = 20.0) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if await self.js(f"Boolean({expression})"):
                return
            await asyncio.sleep(0.3)
        raise TimeoutError(expression)

    async def shot(self, path: Path, clip: dict | None = None, fmt: str = "png", quality: int = 90) -> None:
        # beyond the viewport only when the clip leaves it: a clip of exactly the viewport comes back blank otherwise
        beyond = clip is not None and (clip["y"] + clip["height"] > self.viewport[1] or clip["x"] + clip["width"] > self.viewport[0])
        params: dict = {"format": fmt, "captureBeyondViewport": beyond}
        if fmt in ("jpeg", "webp"):
            params["quality"] = quality
        if clip:
            params["clip"] = {**clip, "scale": 1}
        data = (await self.call("Page.captureScreenshot", params))["data"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
