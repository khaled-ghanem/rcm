"""Write the campaign from posts.py: campaign/pXX-slug/post.md, the post's image or carousel (PNG slides and the PDF
LinkedIn takes as a document post), and the title and end cards of the videos (campaign/_cards/, used by record.py).

    python marketing/_build/render.py            # every post
    python marketing/_build/render.py 2 5         # some posts

Fonts and colours are the platform's (Readex Pro, IBM Plex Sans Arabic; teal-navy, one accent). No gradients, no
emojis, no stock pictures: the screens are the product's own, with synthetic data.
"""

from __future__ import annotations

import asyncio
import html
import sys
from pathlib import Path

from cdp import Browser
from posts import POSTS, TAGS, link

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "marketing" / "campaign"
SHOTS = OUT / "_shots"
FONTS = ROOT / "web" / "node_modules" / "@fontsource"
W, H = 1080, 1350  # 4:5, the tallest LinkedIn shows in the feed
SQUARE = 1080

MARK = ('<svg viewBox="0 0 48 48" width="{s}" height="{s}" aria-hidden="true"><path d="M24 3.5C24 3.5 9 18.6 9 29.2a15 15 0 0 0 30 0'
        'C39 18.6 24 3.5 24 3.5Z" fill="#0f766e"/><path d="M16.5 29.5l5.6 5.4L37.5 17" fill="none" stroke="#fff" '
        'stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"/></svg>')

CSS = f"""
@import url("file://{FONTS}/readex-pro/600.css"); @import url("file://{FONTS}/readex-pro/700.css");
@import url("file://{FONTS}/ibm-plex-sans-arabic/400.css"); @import url("file://{FONTS}/ibm-plex-sans-arabic/500.css");
@import url("file://{FONTS}/ibm-plex-sans-arabic/600.css"); @import url("file://{FONTS}/ibm-plex-sans-arabic/700.css");
@page {{ size: {W}px {H}px; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: #fff; }}
body {{ font-family: "IBM Plex Sans Arabic", sans-serif; color: #0f172a; -webkit-font-smoothing: antialiased; }}
.page {{ width: {W}px; height: {H}px; padding: 84px 88px 72px; display: flex; flex-direction: column; background: #f8fafc;
  page-break-after: always; break-after: page; overflow: hidden; position: relative; }}
.page.square {{ width: {SQUARE}px; height: {SQUARE}px; }}
.page.dark {{ background: #08242a; color: #fff; }}
.top {{ display: flex; justify-content: space-between; align-items: center; font-size: 26px; color: #64748b; }}
.dark .top {{ color: #9cb6ba; }}
.brand {{ display: inline-flex; align-items: center; gap: 12px; font-family: "Readex Pro"; font-weight: 700; font-size: 30px; color: #08242a; }}
.dark .brand {{ color: #fff; }}
.body {{ flex: 1; display: flex; flex-direction: column; justify-content: center; gap: 30px; }}
.foot {{ font-size: 23px; color: #64748b; border-top: 2px solid #e2e8f0; padding-top: 22px; }}
.dark .foot {{ color: #9cb6ba; border-color: rgb(255 255 255 / .14); }}
.kicker {{ font-family: "Readex Pro"; font-weight: 600; font-size: 30px; color: #0f766e; }}
.dark .kicker {{ color: #5eead4; }}
h1, h2 {{ font-family: "Readex Pro"; font-weight: 700; margin: 0; white-space: pre-line; }}
h1 {{ font-size: 88px; line-height: 1.22; }}
h2 {{ font-size: 62px; line-height: 1.32; }}
h2.long {{ font-size: 48px; line-height: 1.45; }}
.sub {{ font-size: 38px; line-height: 1.6; color: #475569; margin: 0; }}
.dark .sub {{ color: #cfe2e4; }}
p.text {{ font-size: 38px; line-height: 1.7; color: #475569; margin: 0; }}
.dark p.text {{ color: #cfe2e4; }}
table {{ width: 100%; border-collapse: collapse; font-size: 32px; background: #fff; border: 2px solid #e2e8f0; border-radius: 16px; overflow: hidden; }}
th {{ text-align: start; background: #f1f5f9; color: #475569; font-weight: 600; padding: 22px 26px; font-size: 28px; }}
td {{ padding: 24px 26px; border-top: 2px solid #e2e8f0; line-height: 1.45; }}
td:last-child {{ font-weight: 700; color: #08242a; }}
ol {{ list-style: none; margin: 0; padding: 0; display: grid; gap: 26px; counter-reset: n; }}
ol li {{ counter-increment: n; display: flex; gap: 24px; align-items: flex-start; font-size: 38px; line-height: 1.5; }}
ol li::before {{ content: counter(n); flex: none; width: 58px; height: 58px; border-radius: 50%; background: #0f766e; color: #fff;
  display: grid; place-items: center; font-family: "Readex Pro"; font-weight: 700; font-size: 30px; margin-top: 2px; }}
.dark ol li::before {{ background: #5eead4; color: #08242a; }}
.buckets {{ display: grid; gap: 22px; }}
.bucket {{ display: flex; align-items: center; gap: 24px; padding: 30px 34px; border-radius: 16px; background: #fff; border: 2px solid #e2e8f0;
  font-family: "Readex Pro"; font-weight: 600; font-size: 42px; color: #0f172a; }}
.dark .bucket {{ background: rgb(255 255 255 / .06); border-color: rgb(255 255 255 / .14); color: #fff; }}
.dot {{ width: 30px; height: 30px; border-radius: 50%; flex: none; }}
.ready .dot {{ background: #22c55e; }} .document .dot {{ background: #f59e0b; }} .close .dot {{ background: #94a3b8; }}
.note {{ font-size: 30px; color: #64748b; margin: 0; }}
.dark .note {{ color: #9cb6ba; }}
.source {{ font-size: 22px; color: #64748b; margin: 0; line-height: 1.5; }}
.dark .source {{ color: #8fb0b4; }}
.shot {{ margin: 0; display: grid; gap: 14px; }}
.shot img {{ width: 100%; max-height: 860px; object-fit: cover; object-position: top; border-radius: 16px; border: 2px solid #e2e8f0; background: #fff; }}
.shot figcaption {{ font-size: 24px; color: #64748b; }}
.pill {{ display: inline-flex; align-self: flex-start; align-items: center; gap: 14px; padding: 22px 38px; border-radius: 999px; background: #f2b14a;
  color: #2b1a02; font-family: "Readex Pro"; font-weight: 700; font-size: 38px; }}
.diagram {{ display: grid; gap: 30px; }}
.hub {{ justify-self: center; padding: 22px 54px; border-radius: 16px; background: #08242a; color: #fff; font-family: "Readex Pro"; font-weight: 700; font-size: 40px; }}
.lanes {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 22px; }}
.lane {{ display: grid; gap: 14px; padding: 24px; border-radius: 16px; background: #fff; border: 2px solid #e2e8f0; }}
.lane b {{ font-family: "Readex Pro"; font-size: 34px; color: #0f766e; text-align: center; }}
.lane span {{ font-size: 28px; text-align: center; padding: 14px 8px; border-radius: 10px; background: #f1f5f9; }}
.offer-row {{ display: grid; grid-template-columns: auto 1fr; gap: 28px; align-items: center; padding: 34px; border-radius: 18px;
  background: rgb(255 255 255 / .06); border: 2px solid rgb(255 255 255 / .14); }}
.offer-row b {{ font-family: "Readex Pro"; font-size: 40px; color: #08242a; background: #5eead4; padding: 14px 28px; border-radius: 999px; white-space: nowrap; }}
.offer-row span {{ font-size: 36px; line-height: 1.5; color: #e6f1f1; }}
.offer-row + .offer-row b {{ background: #f2b14a; }}
.square .body {{ gap: 26px; }}
.card-title {{ font-size: 76px; line-height: 1.28; }}
.station-head {{ display: flex; align-items: center; gap: 22px; }}
.station-n {{ width: 78px; height: 78px; flex: none; border-radius: 50%; background: #0f766e; color: #fff; display: grid; place-items: center;
  font-family: "Readex Pro"; font-weight: 700; font-size: 40px; }}
.dark .station-n {{ background: #f2b14a; color: #2b1a02; }}
.station-place {{ font-family: "Readex Pro"; font-weight: 600; font-size: 36px; color: #0f766e; }}
.dark .station-place {{ color: #5eead4; }}
.station-svc {{ display: grid; gap: 10px; padding: 30px 36px; border-radius: 18px; background: #fff; border: 2px solid #e2e8f0;
  border-inline-start: 10px solid #0f766e; }}
.dark .station-svc {{ background: rgb(255 255 255 / .06); border-color: rgb(255 255 255 / .14); border-inline-start-color: #f2b14a; }}
.station-svc small {{ font-size: 26px; color: #64748b; }}
.dark .station-svc small {{ color: #9cb6ba; }}
.station-svc b {{ font-family: "Readex Pro"; font-size: 42px; color: #08242a; display: flex; align-items: center; gap: 18px; }}
.dark .station-svc b {{ color: #fff; }}
.station-svc span {{ font-size: 32px; line-height: 1.5; color: #475569; }}
.dark .station-svc span {{ color: #cfe2e4; }}
.core-tag {{ font-family: "IBM Plex Sans Arabic"; font-size: 24px; font-weight: 700; padding: 4px 18px; border-radius: 999px; background: #f2b14a; color: #2b1a02; }}
"""


FOOT = "ترياق · استرداد المطالبات المرفوضة في NPHIES"


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def page(slide: dict, i: int, total: int, square: bool = False, foot: str = FOOT) -> str:
    kind = slide["kind"]
    dark = slide.get("dark") or kind in ("cover", "cta", "offer", "card")
    count = f"{i:02d} / {total:02d}" if total > 1 else ""
    parts: list[str] = []
    if slide.get("kicker"):
        parts.append(f'<div class="kicker">{esc(slide["kicker"])}</div>')
    if kind == "cover":
        parts += [f'<h1>{esc(slide["title"])}</h1>', f'<p class="sub">{esc(slide["sub"])}</p>']
    elif kind == "statement":
        size = ' class="long"' if len(slide["title"]) > 55 else ""
        parts += [f'<h2{size}>{esc(slide["title"])}</h2>', f'<p class="text">{esc(slide["body"])}</p>']
    elif kind == "table":
        a, b = slide["head"]
        rows = "".join(f"<tr><td>{esc(x)}</td><td>{esc(y)}</td></tr>" for x, y in slide["rows"])
        parts.append(f"<table><thead><tr><th>{esc(a)}</th><th>{esc(b)}</th></tr></thead><tbody>{rows}</tbody></table>")
    elif kind in ("list", "steps"):
        if slide.get("title"):
            parts.append(f'<h2>{esc(slide["title"])}</h2>' if kind == "list" else f'<h1 class="card-title">{esc(slide["title"])}</h1>')
        parts.append("<ol>" + "".join(f"<li>{esc(x)}</li>" for x in slide["items"]) + "</ol>")
    elif kind == "buckets":
        parts.append(f'<h1 class="card-title">{esc(slide["title"])}</h1>' if slide.get("dark") else f'<h2>{esc(slide["title"])}</h2>')
        parts.append('<div class="buckets">' + "".join(
            f'<div class="bucket {k}"><span class="dot"></span>{esc(label)}</div>' for k, label in slide["items"]) + "</div>")
        if slide.get("note"):
            parts.append(f'<p class="note">{esc(slide["note"])}</p>')
    elif kind == "shot":
        src = (SHOTS / slide["image"]).as_uri()
        parts.append(f'<figure class="shot"><img src="{src}" alt=""><figcaption>{esc(slide["caption"])}</figcaption></figure>')
    elif kind == "diagram":
        lanes = "".join(f'<div class="lane"><b>{esc(c)}</b>' + "".join(f"<span>{esc(x)}</span>" for x in slide["lane"]) + "</div>"
                        for c in slide["clients"])
        parts += [f'<h2>{esc(slide["title"])}</h2>',
                  f'<div class="diagram"><div class="hub">{esc(slide["center"])}</div><div class="lanes">{lanes}</div></div>']
    elif kind == "offer":
        rows = "".join(f'<div class="offer-row"><b>{esc(a)}</b><span>{esc(b)}</span></div>' for a, b in slide["items"])
        parts += [f'<h1 class="card-title">{esc(slide["title"])}</h1>', rows,
                  '<p class="sub">الرابط في أول تعليق</p>']
    elif kind == "cta":
        parts += [f'<h1 class="card-title">{esc(slide["title"])}</h1>', f'<p class="sub">{esc(slide["sub"])}</p>',
                  '<span class="pill">أشعة الرفض مجانًا</span>', '<p class="note">الرابط في أول تعليق</p>']
    elif kind == "station":  # one stop of a claim's journey, what goes wrong there and the service for it
        if slide.get("n"):
            parts.append(f'<div class="station-head"><span class="station-n">{slide["n"]}</span>'
                         f'<span class="station-place">{esc(slide["place"])}</span></div>')
        else:
            parts.append(f'<div class="station-head"><span class="station-place">{esc(slide["place"])}</span></div>')
        name, line = slide["service"]
        core = f'<span class="core-tag">{esc(slide["core"])}</span>' if slide.get("core") else ""
        parts += [f'<h2>{esc(slide["title"])}</h2>', f'<p class="text">{esc(slide["body"])}</p>',
                  f'<div class="station-svc"><small>الخدمة في ترياق</small><b>{esc(name)}{core}</b><span>{esc(line)}</span></div>']
    elif kind == "card":  # a video's title or end card
        parts += [f'<h1 class="card-title">{esc(slide["title"])}</h1>']
        if slide.get("sub"):
            parts.append(f'<span class="pill">{esc(slide["sub"])}</span>')
    if slide.get("source"):
        parts.append(f'<p class="source">{esc(slide["source"])}</p>')
    classes = "page" + (" dark" if dark else "") + (" square" if square else "")
    return (f'<section class="{classes}"><header class="top"><span class="brand">{MARK.format(s=44)}ترياق</span>'
            f'<span dir="ltr">{count}</span></header><main class="body">{"".join(parts)}</main>'
            f'<footer class="foot">{esc(foot)}</footer></section>')


def document(pages: list[str]) -> str:
    return (f'<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><style>{CSS}</style></head>'
            f'<body>{"".join(pages)}</body></html>')


def post_md(p: dict) -> str:
    folder = f"p{p['n']:02d}-{p['slug']}"
    files = {"image": "image.png", "carousel": "carousel.pdf (والصفحات slide-01.png ...)", "video": "video.mp4",
             "poll": "لا صورة: استطلاع LinkedIn"}[p["format"]]
    lines = [f"# المنشور {p['n']:02d}: {folder}", "",
             f"- **الأسبوع:** {p['week']}  ",
             f"- **الشريحة:** {p['audience']}  ",
             f"- **الصيغة:** {p['format']} ← `{files}`  ",
             f"- **النشر:** {p.get('where', 'من حسابك الشخصي، الأحد–الخميس 8–9 صباحًا بتوقيت الرياض، والصفحة تشارك المنشور')}  ",
             f"- **الهدف:** {p['goal']}", "",
             "## النص (عربي)", "", "```", p["ar"].strip(), "", p.get("tags", TAGS), "```", ""]
    if p.get("doc_title"):
        lines += [f"**عنوان المستند عند الرفع:** {p['doc_title']}", ""]
    if p.get("poll"):
        lines += ["**خيارات الاستطلاع (أسبوع واحد):**", ""] + [f"{i}. {o}" for i, o in enumerate(p["poll"], 1)] + [""]
    if p.get("comment"):
        lines += ["## أول تعليق (اكتبه أنت فور النشر)", "", "```", p["comment"].format(link=link(p["n"])), "```", ""]
    if p.get("repost"):
        lines += ["## إعادة النشر من حسابك (خلال 30 دقيقة، بنص شخصي لا مشاركة فارغة)", "", "```", p["repost"].strip(), "```", ""]
    if p.get("spread"):
        lines += ["## ليصل أبعد", "", *[f"- {x}" for x in p["spread"]], ""]
    if p.get("captions"):
        lines += ["## الفيديو", "", f"- العنوان الافتتاحي: «{p['intro'].replace(chr(10), ' ')}»",
                  *[f"- لقطة {i}: «{c}»" for i, c in enumerate(p["captions"], 1)],
                  "- الختام: «أشعة الرفض مجانًا · الرابط في أول تعليق»",
                  "- بلا صوت؛ الكلام على الشاشة. ارفعه كملف فيديو على LinkedIn، وأضف الترجمة التلقائية إن أردت.", ""]
    lines += ["## English version (اختياري، لجمهور إنجليزي)", "", "```", p["en"].strip(), "", "#NPHIES #RevenueCycle #HealthcareClaims", "```", ""]
    if p.get("poll_en"):
        lines += ["Poll options:", ""] + [f"{i}. {o}" for i, o in enumerate(p["poll_en"], 1)] + [""]
    lines += ["## قبل النشر", "", "- [ ] الرابط في التعليق يعمل ويحمل `utm_source` الصحيح",
              "- [ ] لا اسم منشأة أو مريض في النص أو الصورة", "- [ ] الرد على كل تعليق خلال أول ساعة", ""]
    return "\n".join(lines)


async def render(b: Browser, pages: list[str], folder: Path, square: bool = False, pdf: bool = True) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "_render.html"
    tmp.write_text(document(pages), encoding="utf-8")
    width, height = (SQUARE, SQUARE) if square else (W, H)
    await b.size(width, height * len(pages))
    await b.go(tmp.as_uri(), 1.0)
    await b.wait_for("document.readyState === 'complete' && document.querySelectorAll('.page').length")
    await b.js("document.fonts.ready.then(() => true)", await_promise=True)
    await asyncio.sleep(0.8)  # the first page of a fresh browser paints a moment after its fonts arrive
    out = []
    for i in range(len(pages)):
        path = folder / f"slide-{i + 1:02d}.png"
        await b.shot(path, {"x": 0, "y": i * height, "width": width, "height": height})
        out.append(path)
    if pdf:
        data = await b.call("Page.printToPDF", {"printBackground": True, "preferCSSPageSize": True,
                                                "marginTop": 0, "marginBottom": 0, "marginLeft": 0, "marginRight": 0})
        import base64
        (folder / "carousel.pdf").write_bytes(base64.b64decode(data["data"]))
    tmp.unlink()
    return out


async def main(only: set[int]) -> None:
    async with Browser(port=9343) as b:
        for p in POSTS:
            if only and p["n"] not in only:
                continue
            folder = OUT / f"p{p['n']:02d}-{p['slug']}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "post.md").write_text(post_md(p), encoding="utf-8")
            if p["format"] == "carousel":
                pages = [page(s, i + 1, len(p["visual"]), foot=p.get("foot", FOOT)) for i, s in enumerate(p["visual"])]
                await render(b, pages, folder)
            elif p["format"] == "image":
                [png] = await render(b, [page(p["visual"][0], 1, 1)], folder, pdf=False)
                png.rename(folder / "image.png")
            elif p["format"] == "video":
                cards = [page({"kind": "card", "title": p["intro"]}, 1, 1, square=True),
                         page({"kind": "card", "title": "ابدأ بأشعة الرفض", "sub": "مجانًا · الرابط في أول تعليق"}, 1, 1, square=True)]
                made = await render(b, cards, OUT / "_cards" / f"p{p['n']:02d}", square=True, pdf=False)
                made[0].rename(made[0].with_name("intro.png"))
                made[1].rename(made[1].with_name("outro.png"))
            print("rendered", folder.name)


if __name__ == "__main__":
    asyncio.run(main({int(x) for x in sys.argv[1:]}))
