"""Shots of the platform for the site and the posts, with synthetic data only (the sandbox tenant).

Needs the dev API on :8010 and the platform on :5174 (make local-api / local-app, or the commands in
marketing/campaign/README.md). Writes marketing/campaign/_shots/ (the posts; the site's hero is drawn in code since
2026-11-03, web/src/site/components/HeroTour.tsx).

    python marketing/_build/capture.py         # the platform's screens
    python marketing/_build/capture.py xray    # two parts of a synthetic Denial X-ray
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from cdp import APP, Browser

ROOT = Path(__file__).resolve().parents[2]
POSTS = ROOT / "marketing" / "campaign" / "_shots"


async def clip_of(b: Browser, selector: str, height: int | None = None, pad: int = 0) -> dict:
    r = await b.js(f"(() => {{ const r = document.querySelector({selector!r}).getBoundingClientRect(); "
                   "return {x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height}; })()")
    return {"x": max(0, r["x"] - pad), "y": max(0, r["y"] - pad), "width": r["w"] + 2 * pad,
            "height": (height or r["h"]) + 2 * pad}


async def xray(b: Browser) -> None:
    """Two parts of a Denial X-ray made from a synthetic export (the report says so on its face)."""
    import subprocess
    import tempfile

    work = Path(tempfile.mkdtemp(prefix="xray-"))
    py = sys.executable
    subprocess.run([py, "ml/make_demo_export.py", "--out", str(work / "answers.csv")], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL)
    subprocess.run([py, "ml/denial_xray.py", "--raw", str(work / "answers.csv"), "--out", str(work / "xray.html"),
                    "--lang", "ar", "--synthetic"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    await b.size(1000, 900, scale=2)
    await b.go((work / "xray.html").as_uri(), 1.5)
    tops = await b.js("[...document.querySelectorAll('h2')].map(h => ({t: h.textContent, y: h.getBoundingClientRect().top + scrollY}))")
    height = await b.js("document.documentElement.scrollHeight")
    await b.size(1000, height, scale=2)
    await asyncio.sleep(0.5)
    ys = [h["y"] for h in tops]
    await b.shot(POSTS / "xray-top-ar.png", {"x": 0, "y": 0, "width": 1000, "height": ys[1] - 24})
    codes = next(i for i, h in enumerate(tops) if "رموز" in h["t"])
    await b.shot(POSTS / "xray-reasons-ar.png", {"x": 0, "y": ys[codes] - 24, "width": 1000, "height": ys[codes + 1] - ys[codes]})
    print("captured the x-ray")


async def main() -> None:
    if sys.argv[1:] == ["xray"]:
        async with Browser() as b:
            await xray(b)
        return
    async with Browser() as b:
        for lang in ("ar", "en"):
            await b.size(1280, 900, scale=2)
            await b.sign_in(lang)
            # the denied lines, sorted: the first shot of the posts
            await b.go(APP + "/recovery", 2.0)
            await b.wait_for("document.querySelector('[data-testid=tri-table] tbody tr')", 60)
            await b.js("document.querySelector('[data-testid=tri-intake]')?.remove()")
            await asyncio.sleep(0.4)
            clip = await clip_of(b, ".tri-work", height=760, pad=8)
            await b.shot(POSTS / f"worklist-{lang}.png", clip)
            # the lines closed as right, and where they started (who fixes the cause)
            await b.js("document.querySelector('[data-testid=tri-tab-close]').click()")
            await b.wait_for("document.querySelector('[data-testid=tri-owners]')")
            await b.size(720, 900, scale=2.5)  # narrow, so the small table reads at the slide's width
            await asyncio.sleep(1.0)
            clip = await clip_of(b, "[data-testid=tri-owners]", pad=8)
            await b.shot(POSTS / f"closed-owners-{lang}.png", clip)
            await b.size(1280, 900, scale=2)
            await b.js("document.querySelector('[data-testid=tri-tab-all]').click()")
            await asyncio.sleep(1.0)
            # a line that needs one paper: its drawer
            await b.js("document.querySelector('[data-testid=tri-tab-document]').click()")
            await asyncio.sleep(1.5)
            await b.js("document.querySelector('button.btn-paper').click()")
            await b.wait_for("document.querySelector('[data-testid=tri-paper]')")
            await asyncio.sleep(0.8)
            await b.js("document.querySelector('.drawer-body').scrollTop = 0")
            clip = await clip_of(b, ".drawer", height=900)
            await b.shot(POSTS / f"one-paper-{lang}.png", clip)
            print("captured", lang)


asyncio.run(main())
