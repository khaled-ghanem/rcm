import { useEffect, useState } from "react";
import { getBench, type BenchCase, type BenchPage } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";

/** The two-stage intake's test cases in a demonstration organization: what a denial specialist would do with each
 * line and each sample paper, and, once run, what the agent did (rcm/recovery_agent/evaluation/bench.py). */
export function BenchPanel({ onCases, onShow, plain = false }: { onCases: (cases: BenchCase[]) => void; onShow: (claimRef: string) => void;
  /** a page of its own (Recovery settings) rather than a closed section */
  plain?: boolean }) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const fmt = useFmt();
  const [bench, setBench] = useState<BenchPage | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const ar = lang === "ar";

  useEffect(() => {
    if (!token) return;
    getBench(token).then((b) => { setBench(b); onCases(b.written ? b.cases : []); }).catch(() => setBench(null));
  }, [token]); // once per sign-in: onCases is the parent's setter

  async function run() {
    if (!token) return;
    setRunning(true);
    setError(null);
    try {
      setBench(await getBench(token, true));
    } catch (e) {
      setError(e);
    } finally {
      setRunning(false);
    }
  }

  if (!bench) return null;
  const outcome = (c: BenchCase, which: "expected" | "got") => {
    const v = which === "expected" ? c.expected : c.got;
    if (!v) return "-";
    const paper = which === "expected" ? c.expected_paper : c.got_paper;
    return `${enumLabel(t, "tri.bucket", v.bucket)}${paper ? ` · ${ar ? paper.ar : paper.en}` : ` · ${enumLabel(t, "tri.pathway", v.pathway)}`}`;
  };
  const s = bench.summary;

  const body = (
    <>
      <p className="muted small">{t("bench.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {!bench.written ? <p className="muted">{t("bench.notWritten")}</p> : (
        <>
          <div className="row-actions">
            <button type="button" className="btn btn-primary" disabled={running} onClick={() => void run()} data-testid="bench-run">{t("bench.run")}</button>
          </div>
          {running && <Spinner label={t("bench.running")} />}
          {s && (
            <p className={s.lines_ok === s.lines && s.papers_ok === s.papers ? "ok-note" : "banner banner-warn"} data-testid="bench-summary">
              {t("bench.summary", { lines: fmt.num(s.lines_ok), linesTotal: fmt.num(s.lines), papers: fmt.num(s.papers_ok), papersTotal: fmt.num(s.papers) })}
            </p>
          )}
          <div className="table-wrap">
            <table data-testid="bench-table">
              <thead>
                <tr>
                  <th>{t("bench.col.case")}</th><th>{t("bench.col.expected")}</th>{s && <th>{t("bench.col.got")}</th>}
                  <th className="num">{t("bench.col.papers")}</th><th><span className="sr-only">{t("bench.show")}</span></th>
                </tr>
              </thead>
              <tbody>
                {bench.cases.map((c) => (
                  <tr key={c.key} data-testid="bench-row">
                    <td>
                      <Ltr>{c.claim_ref}</Ltr> <span dir="auto">{ar ? c.title_ar : c.title_en}</span>
                      <div className="muted small" dir="auto">{ar ? c.lesson_ar : c.lesson_en}</div>
                    </td>
                    <td dir="auto">{outcome(c, "expected")}</td>
                    {s && (
                      <td>
                        <span className={`status-chip ${c.ok ? "pkg-sent" : "pkg-rejected"}`}>{t(c.ok ? "bench.ok" : "bench.fail")}</span>
                        {!c.ok && <div className="small" dir="auto">{outcome(c, "got")}</div>}
                      </td>
                    )}
                    <td className="num">
                      <Ltr>{s ? `${fmt.num(c.papers.filter((p) => p.ok).length)}/${fmt.num(c.papers.length)}` : fmt.num(c.papers.length)}</Ltr>
                    </td>
                    <td><button type="button" className="link-btn" onClick={() => onShow(c.claim_ref)}>{t("bench.show")}</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
  return plain ? (
    <section className="settings-section" aria-labelledby="bench-h" data-testid="tri-bench">
      <h3 id="bench-h" className="sr-only">{t("bench.title")}</h3>
      {body}
    </section>
  ) : <Disclosure title={t("bench.title")} icon="check" testId="tri-bench">{body}</Disclosure>;
}
