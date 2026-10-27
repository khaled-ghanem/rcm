import { useEffect, useRef, useState } from "react";
import { useT } from "../../../shared/i18n";
import { Ltr } from "../../../shared/components/Common";

/** Record in the browser (MediaRecorder): the recording is handed over as a blob when stopped. */
export function Recorder({ onRecorded }: { onRecorded: (audio: Blob, filename: string) => void }) {
  const t = useT();
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const supported = typeof window !== "undefined" && typeof window.MediaRecorder !== "undefined" && !!navigator.mediaDevices;

  useEffect(() => {
    if (!recording) return;
    const id = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, [recording]);

  async function start() {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      chunks.current = [];
      rec.ondataavailable = (e) => { if (e.data.size) chunks.current.push(e.data); };
      rec.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        const type = rec.mimeType || "audio/webm";
        onRecorded(new Blob(chunks.current, { type }), type.includes("ogg") ? "dictation.ogg" : type.includes("mp4") ? "dictation.m4a" : "dictation.webm");
      };
      rec.start();
      recorder.current = rec;
      setSeconds(0);
      setRecording(true);
    } catch {
      setError(t("dict.record.denied"));
    }
  }

  function stop() {
    recorder.current?.stop();
    setRecording(false);
  }

  if (!supported) return <p className="muted small">{t("dict.record.unsupported")}</p>;
  return (
    <div className="recorder">
      {recording ? (
        <button type="button" className="btn btn-danger btn-lg" onClick={stop}>
          <span className="rec-dot" aria-hidden="true" />{t("dict.record.stop")} <Ltr>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</Ltr>
        </button>
      ) : (
        <button type="button" className="btn btn-primary btn-lg" onClick={() => void start()}>{t("dict.record.start")}</button>
      )}
      {error && <p className="late small">{error}</p>}
    </div>
  );
}
