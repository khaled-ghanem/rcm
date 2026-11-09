import { useEffect, useRef, useState } from "react";
import { useT } from "../../../shared/i18n";
import { Spinner } from "../../../shared/components/Common";

const SCALE = 1.4;
const MAX_PAGES = 30;

function norm(text: string): string {
  return text.toLowerCase().replace(/\s+/g, " ").trim();
}

/**
 * The paper's own pages (docs/recovery_change_plan.md C34): drawn with pdf.js, loaded only when this view opens so the
 * app's first load does not carry it, with the quoted sentences highlighted where they sit on the page. A text item is
 * marked when it is part of a quote (long enough not to light every "the"). The text view stays the fallback.
 */
export function PdfPages({ data, quotes, onFail }: { data: ArrayBuffer; quotes: string[]; onFail: () => void }) {
  const t = useT();
  const host = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "ready">("loading");

  useEffect(() => {
    let stop = false;
    (async () => {
      try {
        const pdfjs = await import("pdfjs-dist");
        const worker = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
        pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
        const doc = await pdfjs.getDocument({ data: new Uint8Array(data.slice(0)) }).promise;
        const wanted = quotes.map(norm).filter((q) => q.length >= 8);
        const el = host.current;
        if (!el || stop) return;
        el.replaceChildren();
        for (let n = 1; n <= Math.min(doc.numPages, MAX_PAGES); n++) {
          const page = await doc.getPage(n);
          const viewport = page.getViewport({ scale: SCALE });
          const box = document.createElement("div");
          box.className = "pdf-page";
          box.style.width = `${viewport.width}px`;
          box.style.height = `${viewport.height}px`;
          const canvas = document.createElement("canvas");
          canvas.width = viewport.width;
          canvas.height = viewport.height;
          box.appendChild(canvas);
          el.appendChild(box);
          const ctx = canvas.getContext("2d");
          if (!ctx) continue;
          await page.render({ canvasContext: ctx, viewport }).promise;
          const text = await page.getTextContent();
          for (const item of text.items) {
            if (!("str" in item)) continue;
            const s = norm(item.str);
            if (s.length < 8 || !wanted.some((q) => q.includes(s) || s.includes(q))) continue;
            const [a, b, , d, e, f] = pdfjs.Util.transform(viewport.transform, item.transform);
            const height = Math.hypot(b, d) || 12;
            const mark = document.createElement("span");
            mark.className = "pdf-mark";
            mark.style.left = `${e}px`;
            mark.style.top = `${f - height}px`;
            mark.style.width = `${item.width * SCALE * Math.sign(a || 1)}px`;
            mark.style.height = `${height}px`;
            box.appendChild(mark);
          }
        }
        if (!stop) setState("ready");
      } catch {
        if (!stop) onFail();
      }
    })();
    return () => { stop = true; };
  }, [data, quotes, onFail]);

  return (
    <div className="pdf-pages" data-testid="pdf-pages">
      {state === "loading" && <Spinner label={t("desk.paper.loadingPages")} />}
      <div ref={host} dir="ltr" />
    </div>
  );
}
