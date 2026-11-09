"""Screen recordings of the platform for the video posts (P04, P07, P11), synthetic data only (the sandbox tenant).

Each video is the post's title card (campaign/_cards/pXX/intro.png, written by render.py), the platform recorded while
a script works it, with the post's captions on the screen, and the end card: square 1080 x 1080 H.264 for the LinkedIn
feed, no sound. The recording is Chrome's own screencast (real clicks through the DevTools input events, a drawn
pointer since headless Chrome draws none); nothing is mocked except the spreadsheet view of P11, which shows the very
file the Excel button downloads.

Needs what capture.py needs plus `pip install imageio-ffmpeg` (it brings its own ffmpeg).

    python marketing/_build/record.py          # the three videos
    python marketing/_build/record.py 7        # one of them

The bench lines SAMPLE-07 (ready), SAMPLE-14 (a procedure; its operative report) and SAMPLE-09 (a clinic note) are
written by the demo reset (rcm.recovery_agent.evaluation.bench), so the same lines are on every sandbox. P04 asks the
agent to prepare SAMPLE-07's package; on a later run the package is already there and the video opens on it.
"""

from __future__ import annotations

import asyncio
import base64
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

import imageio_ffmpeg
import openpyxl
from cdp import API, APP, Browser, dev_token
from posts import POSTS

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "marketing" / "campaign"
CARDS = OUT / "_cards"
SIDE = 1160  # CSS pixels: the narrowest square where the worklist table fits whole (it scrolls sideways below)
FRAME = 1080
FPS = 30
INTRO, OUTRO, FADE = 2.8, 3.4, 0.4

# the caption, the pointer and its click ring; the bench's sample papers are hidden (they are the demo's test tool,
# not the product a customer gets)
OVERLAY = r"""
(() => {
  if (document.getElementById('tq-cur')) return;
  const style = document.createElement('style');
  style.textContent = `
    #tq-cap { position: fixed; left: 50%; bottom: 28px; transform: translateX(-50%); z-index: 2147483646; width: max-content;
      max-width: 88%; background: #08242a; color: #fff; font: 600 32px/1.5 "Readex Pro", "IBM Plex Sans Arabic", sans-serif;
      padding: 14px 28px 16px; border-radius: 14px; text-align: center; direction: rtl; pointer-events: none; opacity: 0;
      box-shadow: 0 12px 32px rgb(8 36 42 / .30); transition: opacity .3s ease; }
    #tq-cap.on { opacity: 1; }
    #tq-cur { position: fixed; left: 0; top: 0; z-index: 2147483647; pointer-events: none; will-change: transform;
      transition: transform .75s cubic-bezier(.45, 0, .25, 1); }
    .tq-ring { position: fixed; z-index: 2147483646; pointer-events: none; width: 46px; height: 46px; margin: -23px 0 0 -23px;
      border-radius: 50%; border: 3px solid #0f766e; animation: tq-ring .55s ease-out forwards; }
    @keyframes tq-ring { from { transform: scale(.3); opacity: .9; } to { transform: scale(1.25); opacity: 0; } }
    [data-testid=tri-samples] { display: none !important; }
    .drawer-body::after { content: ""; display: block; height: 150px; }  /* the last section can rise above the caption */
  `;
  document.head.appendChild(style);
  const cap = document.createElement('div');
  cap.id = 'tq-cap';
  document.body.appendChild(cap);
  const cur = document.createElement('div');
  cur.id = 'tq-cur';
  cur.innerHTML = '<svg width="30" height="30" viewBox="0 0 24 24"><path d="M4 2.5v17.2l4.6-4.4 3 6.6 2.6-1.2-3-6.5h6.4z" '
    + 'fill="#0f172a" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/></svg>';
  document.body.appendChild(cur);
  window.__tq = {
    // the pointer's tip is 5 x 3 pixels into the drawing
    move(x, y) { cur.style.transform = `translate(${x - 5}px, ${y - 3}px)`; },
    jump(x, y) { cur.style.transition = 'none'; this.move(x, y); cur.offsetWidth; cur.style.transition = ''; },
    ring(x, y) { const r = document.createElement('div'); r.className = 'tq-ring'; r.style.left = x + 'px';
      r.style.top = y + 'px'; document.body.appendChild(r); setTimeout(() => r.remove(), 700); },
    say(text) { cap.classList.remove('on'); return new Promise((done) => setTimeout(() => {
      cap.textContent = text; cap.classList.toggle('on', Boolean(text)); setTimeout(done, 300); }, text && cap.textContent ? 300 : 0)); },
    // an eased scroll that takes its time (the browser's smooth scroll is too quick to follow on video)
    scroll(el, top, left, ms) { return new Promise((done) => {
      const y0 = el.scrollTop, x0 = el.scrollLeft, t0 = performance.now();
      const ease = (t) => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
      const step = (now) => { const t = Math.min(1, (now - t0) / ms), k = ease(t);
        if (top != null) el.scrollTop = y0 + (top - y0) * k;
        if (left != null) el.scrollLeft = x0 + (left - x0) * k;
        if (t < 1) requestAnimationFrame(step); else done(); };
      requestAnimationFrame(step); }); },
  };
})()
"""


class Film:
    """Records the page while a scene plays: Chrome's screencast frames (JPEG, with their times) in a folder."""

    def __init__(self, b: Browser, folder: Path) -> None:
        self.b = b
        self.folder = folder
        self.frames: list[tuple[Path, float]] = []
        self.chooser: asyncio.Future | None = None
        self.end = 0.0
        self.cursor = (SIDE * 0.3, SIDE * 0.62)

    def event(self, msg: dict) -> None:
        if msg["method"] == "Page.screencastFrame":
            p = msg["params"]
            path = self.folder / f"{len(self.frames):05d}.jpg"
            path.write_bytes(base64.b64decode(p["data"]))
            self.frames.append((path, p["metadata"]["timestamp"]))
            asyncio.ensure_future(self.b.call("Page.screencastFrameAck", {"sessionId": p["sessionId"]}))
        elif msg["method"] == "Page.fileChooserOpened" and self.chooser is not None and not self.chooser.done():
            self.chooser.set_result(msg["params"])

    async def start(self) -> None:
        self.b.on_event = self.event
        await self.b.call("Page.startScreencast", {"format": "jpeg", "quality": 90, "maxWidth": FRAME,
                                                   "maxHeight": FRAME, "everyNthFrame": 1})

    async def stop(self) -> None:
        self.end = time.time()
        await self.b.call("Page.stopScreencast")
        self.b.on_event = None

    # the scene's verbs

    async def ensure(self) -> None:
        await self.b.js(OVERLAY)
        await self.b.js(f"__tq.jump({self.cursor[0]}, {self.cursor[1]})")

    async def say(self, text: str) -> None:
        await self.b.js(f"__tq.say({json.dumps(text)})", await_promise=True)

    async def wait(self, selector: str, timeout: float = 30) -> None:
        await self.b.wait_for(f"document.querySelector({json.dumps(selector)})", timeout)

    async def centre(self, selector: str) -> tuple[float, float]:
        r = await self.b.js(f"(() => {{ const r = document.querySelector({json.dumps(selector)}).getBoundingClientRect(); "
                            "return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        return r[0], r[1]

    async def point(self, selector: str, hold: float = 0.0) -> tuple[float, float]:
        x, y = await self.centre(selector)
        await self.b.js(f"__tq.move({x}, {y})")
        await asyncio.sleep(0.8)
        await self.b.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        self.cursor = (x, y)
        await asyncio.sleep(hold)
        return x, y

    async def park(self, x: float, y: float, hold: float = 0.0) -> None:
        """Move the pointer out of the way (off the caption and the text being read)."""
        await self.b.js(f"__tq.move({x}, {y})")
        self.cursor = (x, y)
        await asyncio.sleep(0.8 + hold)

    async def click(self, selector: str, hold: float = 0.0) -> None:
        x, y = await self.point(selector, 0.15)
        await self.b.js(f"__tq.ring({x}, {y})")
        for kind in ("mousePressed", "mouseReleased"):
            await self.b.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})
        await asyncio.sleep(hold)

    async def scroll_page(self, selector: str, below_header: int = 92, ms: int = 1100) -> None:
        """Scroll the page until the element sits just under the sticky header."""
        await self.b.js(f"__tq.scroll(document.scrollingElement, document.querySelector({json.dumps(selector)})"
                        f".getBoundingClientRect().top + scrollY - {below_header}, null, {ms})", await_promise=True)

    async def scroll_in(self, box: str, selector: str, gap: int = 16, ms: int = 1200) -> None:
        """Scroll a scrolling box (the drawer) until the element is at its top."""
        await self.b.js(f"(() => {{ const box = document.querySelector({json.dumps(box)}); "
                        f"const el = document.querySelector({json.dumps(selector)}); "
                        f"const top = box.scrollTop + el.getBoundingClientRect().top - box.getBoundingClientRect().top - {gap}; "
                        f"return __tq.scroll(box, Math.min(top, box.scrollHeight - box.clientHeight), null, {ms}); }})()",
                        await_promise=True)

    async def upload(self, selector: str, path: Path) -> None:
        """Click the drop zone's button and pick the file in the chooser it opens, as a person would."""
        await self.b.call("Page.setInterceptFileChooserDialog", {"enabled": True})
        self.chooser = asyncio.get_running_loop().create_future()
        await self.click(selector)
        chosen = await asyncio.wait_for(self.chooser, 10)
        await self.b.call("DOM.setFileInputFiles", {"files": [str(path)], "backendNodeId": chosen["backendNodeId"]})


async def open_worklist(f: Film, lang: str) -> None:
    await f.b.size(SIDE, SIDE)
    await f.b.sign_in(lang)
    await f.b.go(APP + "/recovery", 2.0)
    await f.wait("[data-testid=tri-table] tbody tr", 90)
    await f.b.js("window.scrollTo(0, 0)")
    await f.ensure()
    await asyncio.sleep(0.6)


# the scenes: one function per video, the captions from posts.py


async def p04(f: Film, caps: list[str], work: Path) -> None:
    await f.say(caps[0])
    await asyncio.sleep(2.2)
    await f.scroll_page(".tri-work")
    await asyncio.sleep(0.5)
    for tab in ("all", "ready", "document", "close"):
        await f.point(f"[data-testid=tri-tab-{tab}]", 0.35)
    await f.click("[data-testid=tri-tab-ready]", 1.0)
    await f.wait("[data-testid=tri-row]")
    await f.say(caps[1])
    await f.point("[data-testid=tri-row] td:nth-child(6)", 1.6)
    await f.point("[data-testid=tri-row]:nth-child(2) td:nth-child(6)", 1.2)
    await f.click("[data-testid=tri-row] [data-testid=tri-act]", 1.0)
    await f.wait("[data-testid=pkg-none], [data-testid=pkg-actions]")
    if await f.b.js("Boolean(document.querySelector('[data-testid=pkg-none]'))"):
        await f.click("[data-testid=pkg-none] .btn-primary")
    await f.wait("[data-testid=pkg-actions]", 90)
    await asyncio.sleep(1.2)
    await f.say(caps[2])
    await asyncio.sleep(1.4)
    await f.scroll_in(".drawer-body", "[data-testid=pkg-sheet]")
    await asyncio.sleep(3.0)
    await f.scroll_in(".drawer-body", "[data-testid=pkg-letter]")
    await asyncio.sleep(2.6)
    await f.scroll_in(".drawer-body", "[data-testid=pkg-review]", ms=1000)
    await f.point("[data-testid=pkg-approve]", 2.6)


async def p07(f: Film, caps: list[str], work: Path) -> None:
    paper = work / "operative-report.pdf"
    paper.write_bytes(fetch("/v1/recovery/bench/papers/mn-procedure-enough")[0])
    await f.scroll_page(".tri-work", ms=900)
    await f.say(caps[0])
    await f.click("[data-testid=tri-tab-document]", 1.0)
    await f.wait("[data-line='SAMPLE-14|1']")
    await f.click("[data-line='SAMPLE-14|1'] [data-testid=tri-act]", 0.8)
    await f.wait("[data-testid=tri-paper]")
    await f.scroll_in(".drawer-body", "[data-testid=tri-paper]", ms=500)
    await f.point(".tri-paper-label", 2.6)
    await f.point("[data-testid=tri-look] li", 1.8)
    await f.scroll_in(".drawer-body", "[data-testid=tri-paper] .dropzone", ms=900)
    await f.upload("[data-testid=tri-paper] .dropzone .btn-primary", paper)
    await f.wait("[data-testid=tri-result]", 90)
    await asyncio.sleep(0.6)
    await f.say(caps[1])
    await f.scroll_in(".drawer-body", "[data-testid=tri-result]")
    await f.point("[data-testid=tri-verdict]", 1.2)
    await f.point("[data-testid=tri-quotes] blockquote", 3.2)
    await f.say(caps[2])
    await f.scroll_in(".drawer-body", "[data-testid=tri-text]", gap=60)
    await asyncio.sleep(2.8)
    await f.scroll_in(".drawer-body", "[data-testid=tri-message]", gap=120, ms=900)
    await f.click("[data-testid=tri-message] summary", 0.6)
    await f.scroll_in(".drawer-body", "[data-testid=tri-message]")
    await f.park(SIDE * 0.62, SIDE * 0.3, 2.4)


async def p11(f: Film, caps: list[str], work: Path) -> None:
    sheet = sheet_view(*fetch("/v1/recovery/triage.xlsx?lang=ar&bucket=ready"))
    await f.b.call("Page.setDownloadBehavior", {"behavior": "deny"})
    await f.scroll_page(".tri-work", ms=900)
    await f.click("[data-testid=tri-tab-ready]", 0.8)
    await f.wait("[data-testid=tri-row]")
    await f.say(caps[0])
    await f.point("[data-testid=tri-row] td:nth-child(6)", 1.6)
    await f.point("[data-testid=tri-row]:nth-child(3) td:nth-child(6)", 1.0)
    await f.point("[data-testid=tri-row]:nth-child(2) td:nth-child(7)", 1.4)
    await f.say(caps[1])
    await f.click("[data-testid=tri-export]", 0.9)
    await f.b.js(f"document.body.insertAdjacentHTML('beforeend', {json.dumps(sheet)}); "
                 "requestAnimationFrame(() => requestAnimationFrame(() => document.getElementById('tq-sheet').classList.add('on')))")
    await asyncio.sleep(2.2)
    # along the row to its end: the action, the paper if one is needed, and where the problem started
    await f.b.js("(() => { const g = document.querySelector('#tq-sheet .grid'); "
                 "return __tq.scroll(g, null, -(g.scrollWidth - g.clientWidth), 2400); })()", await_promise=True)
    await asyncio.sleep(2.6)
    await f.b.js("document.getElementById('tq-sheet').classList.remove('on'); "
                 "setTimeout(() => document.getElementById('tq-sheet').remove(), 400)")
    await asyncio.sleep(0.6)
    await f.say(caps[2])
    await f.click("[data-testid=tri-tab-document]", 1.0)
    await f.wait("[data-line='SAMPLE-09|1']")
    await f.click("[data-line='SAMPLE-09|1'] [data-testid=tri-act]", 0.8)
    await f.wait("[data-testid=tri-paper]")
    await f.scroll_in(".drawer-body", "[data-testid=tri-paper]", ms=500)
    await f.point(".tri-paper-label", 3.4)
    await f.point("[data-testid=tri-look] li", 2.0)


SCENES = {4: p04, 7: p07, 11: p11}


def fetch(path: str) -> tuple[bytes, str]:
    """A file from the dev API as the sandbox's operator: its bytes and its name."""
    req = urllib.request.Request(API + path, headers={"Authorization": f"Bearer {dev_token()}"})
    with urllib.request.urlopen(req) as res:
        disposition = res.headers.get("content-disposition", "")
        # an Arabic name comes encoded (RFC 5987: filename*=utf-8''...), a Latin one plain
        name = re.search(r"filename\*=utf-8''([^;]+)", disposition, re.I) or re.search(r'filename="?([^";]+)', disposition)
        return res.read(), urllib.parse.unquote(name.group(1)) if name else Path(path.split("?")[0]).name


def sheet_view(data: bytes, name: str, rows: int = 40) -> str:
    """The downloaded workbook as a plain spreadsheet window: its real cells, sheet names and file name."""
    import io

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    first = book.worksheets[0]
    cells = [list(r) for r in first.iter_rows(min_row=1, max_row=rows, values_only=True)]
    width = max(len(r) for r in cells)
    letters = [chr(ord("A") + i) for i in range(width)]
    # the file sets no widths: give each column what a spreadsheet's autofit would on the rows in view
    def span(v: object) -> float:  # Latin capitals and digits run wider than Arabic letters
        return sum(9.4 if ord(ch) < 128 else 7.4 for ch in str(v)) if v is not None else 0

    sizes = [round(min(340, max(64, 26 + max(span(r[i]) if i < len(r) else 0 for r in cells[:11])))) for i in range(width)]

    def cell(v: object) -> str:
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        if isinstance(v, int | float):
            return f'<td class="num"><div>{v:,}</div></td>'
        return f"<td><div>{html.escape(str(v)) if v is not None else ''}</div></td>"

    head = "".join(f'<th data-col="{c}" style="width:{w}px">{c}</th>' for c, w in zip(letters, sizes, strict=False))
    body = "".join(f"<tr class=\"{'first' if i == 0 else ''}\"><th>{i + 1}</th>{''.join(cell(v) for v in r)}</tr>"
                   for i, r in enumerate(cells))
    tabs = "".join(f"<span class=\"{'on' if i == 0 else ''}\">{html.escape(ws.title)}</span>"
                   for i, ws in enumerate(book.worksheets))
    return f"""<div id="tq-sheet" dir="rtl"><style>
#tq-sheet {{ position: fixed; inset: 0; z-index: 2147483640; background: #fff; display: flex; flex-direction: column;
  font: 15px/1.45 "IBM Plex Sans Arabic", sans-serif; color: #0f172a; opacity: 0; transition: opacity .35s ease; }}
#tq-sheet.on {{ opacity: 1; }}
#tq-sheet .bar {{ display: flex; align-items: center; gap: 10px; height: 52px; padding: 0 20px; background: #f1f5f9;
  border-bottom: 1px solid #cbd5e1; font-weight: 600; }}
#tq-sheet .bar svg {{ flex: none; }}
#tq-sheet .grid {{ flex: 1; overflow: hidden; }}
#tq-sheet table {{ border-collapse: collapse; table-layout: fixed; width: max-content; }}
#tq-sheet th, #tq-sheet td {{ border: 1px solid #e2e8f0; padding: 6px 10px; text-align: start; vertical-align: top;
  overflow: hidden; }}
#tq-sheet td {{ height: 100px; }}
#tq-sheet td div {{ display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; }}
#tq-sheet thead th {{ background: #f8fafc; color: #64748b; font-weight: 500; text-align: center; height: 30px; padding: 4px; }}
#tq-sheet tbody th {{ background: #f8fafc; color: #64748b; font-weight: 500; width: 44px; text-align: center; }}
#tq-sheet tr.first td {{ font-weight: 700; background: #f1f5f9; height: 52px; }}
#tq-sheet td.num {{ font-variant-numeric: tabular-nums; direction: ltr; text-align: end; }}
#tq-sheet .tabs {{ display: flex; gap: 2px; height: 40px; align-items: stretch; padding: 0 16px; background: #f1f5f9;
  border-top: 1px solid #cbd5e1; }}
#tq-sheet .tabs span {{ padding: 8px 18px; color: #475569; }}
#tq-sheet .tabs span.on {{ background: #fff; color: #0f766e; font-weight: 600; border-bottom: 3px solid #0f766e; }}
</style>
<div class="bar"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#0f766e" stroke-width="1.8"
stroke-linejoin="round"><path d="M14 3H6v18h12V7z"/><path d="M14 3v4h4M9 12h6M9 16h6"/></svg><span dir="ltr">{html.escape(name)}</span></div>
<div class="grid"><table><thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table></div>
<div class="tabs">{tabs}</div></div>"""


def encode(film: Film, n: int, target: Path) -> float:
    """Title card, the recording and the end card into one MP4; the recording's frames keep their real timing."""
    listing = film.folder / "frames.txt"
    lines = []
    # each frame lasts until the next one, exactly: Chrome sends up to 60 a second while things move, and rounding
    # those up to 1/FPS would stretch the timeline past the end card (the fps filter drops the extra frames instead)
    for (path, at), nxt in zip(film.frames, [t for _, t in film.frames[1:]] + [film.end], strict=True):
        lines += [f"file '{path.name}'", f"duration {max(nxt - at, 0.0005):.4f}"]
    lines.append(f"file '{film.frames[-1][0].name}'")
    listing.write_text("\n".join(lines))
    screen = film.end - film.frames[0][1]
    # the screencast comes at CSS size: lanczos down to 1080, in the TV range players expect
    fit = f"scale={FRAME}:{FRAME}:force_original_aspect_ratio=decrease:flags=lanczos:out_range=tv,pad={FRAME}:{FRAME}:(ow-iw)/2:(oh-ih)/2:color=white,setsar=1,fps={FPS},format=yuv420p"
    first = INTRO + screen - FADE
    graph = (f"[0]{fit}[a];[1]{fit}[b];[2]{fit}[c];"
             f"[a][b]xfade=transition=fade:duration={FADE}:offset={INTRO - FADE}[ab];"
             f"[ab][c]xfade=transition=fade:duration={FADE}:offset={first - FADE:.3f}[v]")
    cards = CARDS / f"p{n:02d}"
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
           "-loop", "1", "-framerate", str(FPS), "-t", str(INTRO), "-i", str(cards / "intro.png"),
           "-f", "concat", "-safe", "0", "-i", str(listing),
           "-loop", "1", "-framerate", str(FPS), "-t", str(OUTRO), "-i", str(cards / "outro.png"),
           "-filter_complex", graph, "-map", "[v]", "-c:v", "libx264", "-preset", "slow", "-crf", "20",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)]
    subprocess.run(cmd, check=True)
    return INTRO + screen + OUTRO - 2 * FADE


async def main(only: set[int]) -> None:
    for p in POSTS:
        if p["format"] != "video" or (only and p["n"] not in only):
            continue
        if not (CARDS / f"p{p['n']:02d}" / "intro.png").exists():
            sys.exit(f"no title card for P{p['n']:02d}: run render.py {p['n']} first")
        work = Path(tempfile.mkdtemp(prefix=f"teriaq-p{p['n']:02d}-"))
        async with Browser(port=9360 + p["n"]) as b:
            film = Film(b, work)
            await open_worklist(film, "ar")
            await film.start()
            await asyncio.sleep(0.4)
            await SCENES[p["n"]](film, p["captions"], work)
            await asyncio.sleep(0.4)
            await film.stop()
        target = OUT / f"p{p['n']:02d}-{p['slug']}" / "video.mp4"
        seconds = encode(film, p["n"], target)
        shutil.rmtree(work, ignore_errors=True)
        # Chrome sends a frame only when the screen changes: a long still is a hold, or a stalled screencast
        times = [t for _, t in film.frames] + [film.end]
        still = max(b - a for a, b in zip(times, times[1:], strict=False))
        print(f"recorded {target.parent.name}: {seconds:.1f} s, {len(film.frames)} frames, longest still {still:.1f} s")


if __name__ == "__main__":
    asyncio.run(main({int(x) for x in sys.argv[1:]}))
