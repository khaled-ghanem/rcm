import { useCallback, useEffect, useState } from "react";
import { decideChat, getChat, sayToAgent, type ChatMessage } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { useLang, useT } from "../../../shared/i18n";
import { ErrorBanner, Ltr } from "../../../shared/components/Common";

const POLL_MS = 3000;

/**
 * Talking to the agent about the package (backlog 16): "remove point 5", "remove the lines about the settlement
 * center", a question about the evidence, or a rewording (the model, in the background). Every change is a proposal
 * the person applies (checked again by the verifier) or dismisses; nothing changes by itself.
 */
export function PackageChat({ packageId, canEdit, draft, onApplied }: {
  packageId: number; canEdit: boolean; draft: boolean; onApplied: () => void;
}) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [model, setModel] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    if (!token) return;
    getChat(token, packageId).then((r) => { setMessages(r.messages); setModel(r.model); }).catch(setError);
  }, [token, packageId]);
  useEffect(load, [load]);
  const working = messages.some((m) => m.status === "working");
  useEffect(() => {
    if (!working) return;
    const id = window.setTimeout(load, POLL_MS);
    return () => window.clearTimeout(id);
  }, [working, load, messages]);

  async function send() {
    if (!token || !text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await sayToAgent(token, packageId, text.trim());
      setText("");
      load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function decide(m: ChatMessage, action: "apply" | "dismiss") {
    if (!token) return;
    try {
      await decideChat(token, m.id, action);
      load();
      if (action === "apply") onApplied();
    } catch (e) {
      setError(e);
    }
  }

  const said = (m: ChatMessage) => (m.role === "person" ? m.text : lang === "ar" ? m.text_ar : m.text_en) ?? "";
  return (
    <div className="pkg-chat" data-testid="pkg-chat">
      <p className="muted small">{t(model ? "chat.lede" : "chat.ledeNoModel")}</p>
      {messages.length > 0 && (
        <ol className="plain chat-list" aria-live="polite">
          {messages.map((m) => (
            <li key={m.id} className={`chat-msg chat-${m.role}`} data-testid={`chat-${m.role}`}>
              <p dir="auto">{said(m)}</p>
              {m.evidence?.map((e) => <p key={e.id} className="small evidence-line" dir="auto"><Ltr>[{e.n}]</Ltr> {e.summary}</p>)}
              {m.status === "proposed" && m.proposal && (
                <>
                  <pre className="chat-proposal" dir="auto">{lang === "ar" ? m.proposal.letter_ar : m.proposal.letter_en}</pre>
                  {canEdit && draft && (
                    <div className="row-actions">
                      <button type="button" className="btn btn-primary btn-sm" onClick={() => void decide(m, "apply")} data-testid="chat-apply">{t("chat.apply")}</button>
                      <button type="button" className="btn btn-sm" onClick={() => void decide(m, "dismiss")}>{t("chat.dismiss")}</button>
                    </div>
                  )}
                </>
              )}
              {m.status === "applied" && <p className="muted small">{t("chat.applied")}</p>}
              {m.status === "dismissed" && <p className="muted small">{t("chat.dismissed")}</p>}
            </li>
          ))}
        </ol>
      )}
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {canEdit && (
        <form className="chat-form" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <input value={text} onChange={(e) => setText(e.target.value)} dir="auto" maxLength={1000} disabled={busy}
            placeholder={t("chat.placeholder")} aria-label={t("chat.label")} data-testid="chat-input" />
          <button type="submit" className="btn" disabled={busy || !text.trim()} data-testid="chat-send">{t("chat.send")}</button>
        </form>
      )}
    </div>
  );
}
