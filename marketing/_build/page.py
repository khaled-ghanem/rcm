"""Write the LinkedIn company page's images: campaign/_page/logo.png (the mark, square) and cover-ar.png / cover-en.png.

    python marketing/_build/page.py

The page is the company's home, not a campaign post: it says the category (AI for the Saudi healthcare revenue cycle)
and the whole cycle the services cover, before the claim goes to NPHIES and after the payer answers. The posts carry
the offer (Recovery and the Denial X-ray).

The logo is the site's mark alone (a word is unreadable at the 32 px LinkedIn shows beside a post). The banner keeps its
words in the middle: on a computer the page's logo covers a bottom corner, and a phone crops the sides.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from cdp import Browser

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "marketing" / "campaign" / "_page"
FONTS = ROOT / "web" / "node_modules" / "@fontsource"
LOGO = 400  # LinkedIn asks for 300 x 300 or more
COVER_W, COVER_H = 1128, 191  # LinkedIn's banner size, written at twice the pixels

MARK = ('<svg viewBox="0 0 48 48" width="{s}" height="{s}" aria-hidden="true"><defs><linearGradient id="g" x1="8" y1="4" '
        'x2="40" y2="46" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#1FC2AE"/><stop offset="1" '
        'stop-color="#0A5C63"/></linearGradient></defs><path d="M24 3.5C24 3.5 9 18.6 9 29.2a15 15 0 0 0 30 0C39 18.6 '
        '24 3.5 24 3.5Z" fill="url(#g)"/><path d="M16.5 29.5l5.6 5.4L37.5 17" fill="none" stroke="#fff" '
        'stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"/></svg>')

CSS = f"""
@import url("file://{FONTS}/readex-pro/500.css"); @import url("file://{FONTS}/readex-pro/700.css");
@import url("file://{FONTS}/ibm-plex-sans-arabic/500.css"); @import url("file://{FONTS}/ibm-plex-sans-arabic/700.css");
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; -webkit-font-smoothing: antialiased; }}
.logo {{ width: {LOGO}px; height: {LOGO}px; display: grid; place-items: center; background: #fff; }}
.cover {{ width: {COVER_W}px; height: {COVER_H}px; background: #08242a; color: #fff; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 12px; padding: 0 210px; text-align: center; }}
.cover[lang="ar"] {{ font-family: "IBM Plex Sans Arabic", sans-serif; }}
.cover[lang="en"] {{ font-family: "Readex Pro", sans-serif; }}
.cover .sig {{ margin: 0; font-size: 13px; font-weight: 500; color: #5eead4; letter-spacing: .01em; }}
.cover h1 {{ margin: 0; font-size: 25px; font-weight: 700; line-height: 1.3; text-wrap: balance; }}
.cycle {{ display: flex; align-items: center; justify-content: center; gap: 10px; flex-wrap: nowrap; font-size: 12.5px;
  font-weight: 500; color: #c9dadc; white-space: nowrap; }}
.cycle b {{ font-weight: 700; color: #5eead4; }}
.cycle i {{ font-style: normal; color: #4b6b70; }}
.cycle .rule {{ width: 1px; height: 14px; background: #2c4a4f; }}
"""

COVERS = {
    "ar": {"sig": "كل ريال مرفوض له ترياق",
           "h1": "ذكاء اصطناعي لدورة الإيرادات الصحية، قبل الرفع على NPHIES وبعد الرد",
           "before": ("قبل الرفع", ("التوثيق والترميز", "الموافقات المسبقة", "فحص المطالبات")),
           "after": ("بعد الرد", ("استرداد المرفوضات", "تحليلات الرفض"))},
    "en": {"sig": "Every denied riyal has a Teriaq",
           "h1": "AI for the Saudi healthcare revenue cycle, before NPHIES submission and after the payer answers",
           "before": ("Before", ("Documentation & coding", "Prior auth check", "Claim check")),
           "after": ("After", ("Denial recovery", "Denial insights"))},
}


def cover(lang: str) -> str:
    c = COVERS[lang]
    dot = "<i>·</i>"

    def half(label: str, names: tuple[str, ...]) -> str:
        return f"<span><b>{label}</b> {dot.join(f' {n} ' for n in names)}</span>"

    return (f'<div class="cover" dir="{"rtl" if lang == "ar" else "ltr"}" lang="{lang}"><p class="sig">{c["sig"]}</p>'
            f'<h1>{c["h1"]}</h1><div class="cycle">{half(*c["before"])}<span class="rule"></span>{half(*c["after"])}</div>'
            "</div>")


async def shoot(b: Browser, body: str, name: str, width: int, height: int, scale: float) -> None:
    tmp = OUT / "_render.html"
    tmp.write_text(f'<!doctype html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body>{body}</body></html>',
                   encoding="utf-8")
    await b.size(width, height, scale=scale)
    await b.go(tmp.as_uri(), 1.0)
    await b.js("document.fonts.ready.then(() => true)", await_promise=True)
    await asyncio.sleep(0.5)
    await b.shot(OUT / name, {"x": 0, "y": 0, "width": width, "height": height})
    tmp.unlink()


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "cover.png").unlink(missing_ok=True)  # the first, recovery-only banner
    async with Browser(port=9363) as b:
        await shoot(b, f'<div class="logo">{MARK.format(s=int(LOGO * 0.72))}</div>', "logo.png", LOGO, LOGO, 1)
        for lang in COVERS:
            await shoot(b, cover(lang), f"cover-{lang}.png", COVER_W, COVER_H, 2)
    print(OUT)


if __name__ == "__main__":
    asyncio.run(main())
