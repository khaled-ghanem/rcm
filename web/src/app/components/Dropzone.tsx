import { useRef, useState, type DragEvent } from "react";
import { useT } from "../../shared/i18n";

/** The drop area every upload screen uses. Hands the chosen file to `onFile`; checking it is the caller's job. */
export function Dropzone({ onFile, disabled, hint, title, accept = ".xlsx,.csv" }: {
  onFile: (file: File | undefined) => void; disabled?: boolean; hint?: string; title?: string; accept?: string;
}) {
  const t = useT();
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    onFile(e.dataTransfer.files[0]);
  }

  return (
    <div
      className={`dropzone${dragging ? " is-drag" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
    >
      <span className="drop-icon" aria-hidden="true">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5" /><path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" />
        </svg>
      </span>
      <p className="drop-title">{title ?? t("upload.drop")}</p>
      <p className="muted">{t("upload.or")}</p>
      <button type="button" className="btn btn-primary" disabled={disabled} onClick={() => input.current?.click()}>
        {t("upload.choose")}
      </button>
      <p className="muted small drop-hint">{hint ?? t("upload.formats")}</p>
      <input
        ref={input}
        type="file"
        hidden
        accept={accept}
        aria-label={t("upload.fileLabel")}
        data-testid="file-input"
        onChange={(e) => {
          onFile(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
    </div>
  );
}
