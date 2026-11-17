import { useState, type FormEvent } from "react";
import { searchCodes, type CodeSuggestion, type PhraseCodes } from "../../../shared/api/dictation";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useT } from "../../../shared/i18n";
import { Ltr } from "../../../shared/components/Common";

export interface Picked extends CodeSuggestion {
  quantity?: number;
  amount?: number;
}

/** The codes a phrase may mean, each with its official English description; the doctor ticks the right ones. */
export function CodePicker({ title, system, groups, picked, onToggle, onReplace, withAmounts, onAmount }: {
  title: string;
  system: "icd10am" | "sbs";
  groups: PhraseCodes[];
  picked: Picked[];
  onToggle: (s: CodeSuggestion) => void;
  /** A more specific code chosen for an unspecified one: the unspecified code leaves the picked list, this one joins. */
  onReplace?: (from: string, to: CodeSuggestion) => void;
  withAmounts?: boolean;
  onAmount?: (code: string, field: "quantity" | "amount", value: number) => void;
}) {
  const { token } = useAuth();
  const t = useT();
  const [q, setQ] = useState("");
  const [found, setFound] = useState<CodeSuggestion[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const isPicked = (code: string) => picked.some((p) => p.code === code);
  const search = async (e: FormEvent) => {
    e.preventDefault();
    if (!token || !q.trim()) return;
    try {
      setFound((await searchCodes(token, q.trim(), system)).suggestions);
      setError(null);
    } catch (err) {
      setError(err);
    }
  };
  const row = (s: CodeSuggestion, key: string) => (
    <li key={key}>
      <label className={`code-option${isPicked(s.code) ? " is-picked" : ""}`}>
        <input type="checkbox" checked={isPicked(s.code)} onChange={() => onToggle(s)} />
        <span className="code-main">
          <span className="code-desc" lang="en" dir="ltr">{s.official_english_description}</span>
          <span className="small muted"><Ltr>{s.code}</Ltr> · {s.code_type}</span>
        </span>
        <span className={`pill conf-${s.confidence}`}>{enumLabel(t, "confidence", s.confidence)}</span>
      </label>
    </li>
  );
  return (
    <section className="card code-picker" aria-label={title}>
      <h3 className="card-title">{title}</h3>
      {groups.length === 0 && <p className="muted small">{t("dict.codes.none")}</p>}
      {groups.map((g) => (
        <div key={g.phrase} className="code-group">
          <p className="small"><span className="muted">{t(g.source === "history" ? "dict.codes.history" : "dict.codes.said")}</span> <bdi lang="en">{g.phrase}</bdi></p>
          {g.confidence === "low" && g.suggestions.length > 0 && <p className="muted small" data-testid="codes-low">{t("dict.codes.lowNote")}</p>}
          <ul className="code-list">{g.suggestions.filter((s, i) => i === 0 || !g.specify?.some((o) => o.code === s.code))
            .map((s) => row(s, `${g.phrase}|${s.code}`))}</ul>
          {g.specify && g.specify.length > 0 && g.suggestions[0] && onReplace && (
            <div className="code-specify" data-testid="code-specify">
              <p className="small">{t("dict.codes.specify")}</p>
              <div className="code-specify-options">
                {g.specify.map((o) => (
                  <button key={o.code} type="button" className={`chip${isPicked(o.code) ? " is-picked" : ""}`}
                    aria-pressed={isPicked(o.code)} onClick={() => onReplace(g.suggestions[0].code, o)}>
                    <span lang="en" dir="ltr">{o.official_english_description}</span> <Ltr>{o.code}</Ltr>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      ))}
      <form className="code-search" onSubmit={(e) => void search(e)}>
        <label className="sr-only" htmlFor={`search-${system}`}>{t("dict.codes.search")}</label>
        <input id={`search-${system}`} dir="ltr" value={q} placeholder={t("dict.codes.search")} onChange={(e) => setQ(e.target.value)} />
        <button type="submit" className="btn">{t("dict.codes.find")}</button>
      </form>
      {error != null && <p className="late small">{errorMessage(error, t)}</p>}
      {found && <ul className="code-list">{found.map((s) => row(s, `found|${s.code}`))}</ul>}
      {picked.length > 0 && (
        <div className="picked">
          <h4>{t("dict.codes.picked", { n: picked.length })}</h4>
          <ul className="plain">
            {picked.map((p) => (
              <li key={p.code} className="picked-row">
                <span><Ltr>{p.code}</Ltr> <span lang="en" dir="ltr">{p.official_english_description}</span></span>
                {withAmounts && onAmount && (
                  <span className="picked-amounts">
                    <label>{t("dict.qty")} <input type="number" min={1} step={1} value={p.quantity ?? 1}
                      onChange={(e) => onAmount(p.code, "quantity", Number(e.target.value))} /></label>
                    <label>{t("dict.amount")} <input type="number" min={0} step="any" value={p.amount ?? 0}
                      onChange={(e) => onAmount(p.code, "amount", Number(e.target.value))} /></label>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
