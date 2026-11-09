import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { downloadBatchResult, errorMessage, getBatch, getBatches, type BatchStatus } from "../../shared/api/client";
import {
  DISMISS_REASONS, ISSUE_KINDS, getWorklist, markIssue,
  type DismissReason, type Issue, type IssueKind, type WorkRequest, type WorklistPage as Page,
} from "../../shared/api/worklist";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { Icon } from "../../shared/components/Icon";
import { TrafficLight } from "../components/TrafficLight";
import { RiskDot, RiskPill, SourcePill } from "../components/worklist/RiskPill";
import { enumLabel, useLang, useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

import { canChange } from "../../shared/roles";

const PAGE_SIZE = 25;

/** Without a batch id: open the newest checked file's list (or say there is none yet). */
function LatestRedirect() {
  const { token } = useAuth();
  const t = useT();
  const navigate = useNavigate();
  const [none, setNone] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (!token) return;
    getBatches(token, "audit").then((r) => {
      const done = r.batches.find((b) => b.status === "done");
      if (done) navigate(`/prior-auth/worklist/${encodeURIComponent(done.batch_id)}`, { replace: true });
      else setNone(true);
    }).catch(setError);
  }, [token, navigate]);
  if (error) return <ErrorBanner message={errorMessage(error, t)} />;
  if (!none) return <Spinner label={t("common.loading")} />;
  return (
    <section className="empty-state">
      <h2 className="view-title">{t("nav.worklist")}</h2>
      <p className="lede">{t("worklist.none")}</p>
      <Link className="btn btn-primary" to="/prior-auth#intake">{t("today.upload")}</Link>
    </section>
  );
}

function IssueCard({ issue, canMark, onMark }: {
  issue: Issue;
  canMark: boolean;
  onMark: (issue: Issue, status: "done" | "dismissed" | "open", reason?: DismissReason) => Promise<void>;
}) {
  const t = useT();
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState<DismissReason>("already_documented");
  const [busy, setBusy] = useState(false);
  const act = async (status: "done" | "dismissed" | "open", why?: DismissReason) => {
    setBusy(true);
    try {
      await onMark(issue, status, why);
      setAsking(false);
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className={`issue-card${issue.mark ? " is-marked" : ""}`}>
      <div className="issue-top">
        <span className="issue-kind">
          {enumLabel(t, "kind", issue.kind)}
          {issue.code ? <> · <Ltr>{issue.code}</Ltr></> : null}
        </span>
        {issue.mark && (
          <span className={`pill mark-${issue.mark}`}>
            {issue.mark === "done" ? t("worklist.marked.done") : t("worklist.marked.dismissed", { reason: enumLabel(t, "dismiss", issue.mark_reason) })}
          </span>
        )}
      </div>
      <h3 className="issue-title">{issue.title}</h3>
      {issue.service && <p className="issue-line"><bdi>{issue.service}</bdi></p>}
      {issue.why && <p className="issue-why">{issue.why}</p>}
      {issue.fix && <p className="issue-fix"><strong>{t("worklist.fix")}</strong> {issue.fix}</p>}
      <div className="issue-foot">
        <SourcePill issue={issue} />
        {canMark && (
          <span className="issue-actions">
            {issue.mark ? (
              <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => void act("open")}>{t("worklist.undo")}</button>
            ) : (
              <>
                <button type="button" className="btn" disabled={busy} onClick={() => setAsking((a) => !a)} aria-expanded={asking}>
                  {t("worklist.notProblem")}
                </button>
                <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void act("done")}>
                  <Icon name="ok" />{t("worklist.done")}
                </button>
              </>
            )}
          </span>
        )}
      </div>
      {asking && !issue.mark && (
        <div className="dismiss-form">
          <label htmlFor={`why-${issue.key}`}>{t("worklist.dismiss.label")}</label>
          <select id={`why-${issue.key}`} value={reason} onChange={(e) => setReason(e.target.value as DismissReason)}>
            {DISMISS_REASONS.map((r) => <option key={r} value={r}>{enumLabel(t, "dismiss", r)}</option>)}
          </select>
          <button type="button" className="btn" disabled={busy} onClick={() => void act("dismissed", reason)}>{t("worklist.dismiss.save")}</button>
          <p className="muted small">{t("worklist.dismiss.note")}</p>
        </div>
      )}
    </li>
  );
}

function RequestDetail({ request, canMark, onMark, onNext }: {
  request: WorkRequest;
  canMark: boolean;
  onMark: (issue: Issue, status: "done" | "dismissed" | "open", reason?: DismissReason) => Promise<void>;
  onNext: (() => void) | null;
}) {
  const t = useT();
  const fmt = useFmt();
  return (
    <article className="card request-detail" aria-labelledby="req-h" tabIndex={-1}>
      <header className="request-head">
        <div>
          <h2 id="req-h">{t("worklist.request")} <Ltr>{request.request_id}</Ltr></h2>
          <p className="muted small">
            {[request.payer, request.department].filter(Boolean).map((x, i) => <span key={i}>{i ? " · " : ""}<bdi>{x}</bdi></span>)}
            {request.service_date ? <> · <Ltr>{request.service_date}</Ltr></> : null}
          </p>
        </div>
        <div className="request-figures">
          <span className="request-amount"><Ltr>{fmt.amount(request.amount)}</Ltr> {t("kpi.sar")}</span>
          <RiskPill risk={request.risk} />
          {request.max_p_cut != null && <span className="muted small">{t("worklist.chance", { p: fmt.pct(request.max_p_cut) })}</span>}
        </div>
      </header>
      <p className="pa-scope">{t("pa.desk.resultNote")}</p>
      <h3 className="section-label">{t("worklist.beforeSending")}</h3>
      <ul className="issue-list">
        {request.issues.map((issue) => <IssueCard key={issue.key} issue={issue} canMark={canMark} onMark={onMark} />)}
      </ul>
      <h3 className="section-label">{t("worklist.lines")}</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">{t("worklist.col.service")}</th>
              <th scope="col">{t("worklist.col.code")}</th>
              <th scope="col">{t("worklist.col.light")}</th>
              <th scope="col" className="num">{t("worklist.col.amount")}</th>
            </tr>
          </thead>
          <tbody>
            {request.lines.map((line) => (
              <tr key={line.row}>
                <th scope="row"><bdi>{line.service ?? "-"}</bdi>{line.has_issue ? <span className="badge badge-sm">{t("worklist.hasIssue")}</span> : null}</th>
                <td><Ltr>{line.service_code ?? "-"}</Ltr></td>
                <td><TrafficLight light={line.light} /></td>
                <td className="num"><Ltr>{fmt.amount(line.amount)}</Ltr></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <footer className="request-foot">
        <p className="muted small">{t("worklist.saved")}</p>
        {onNext && <button type="button" className="btn" onClick={onNext}>{t("worklist.next")}<Icon name="arrow" flip /></button>}
      </footer>
    </article>
  );
}

function Worklist({ batchId }: { batchId: string }) {
  const { token, me } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const { lang } = useLang();
  const [params, setParams] = useSearchParams();
  const [batch, setBatch] = useState<BatchStatus | null>(null);
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [openOnly, setOpenOnly] = useState(false);
  const [pageNo, setPageNo] = useState(1);
  const kind = (ISSUE_KINDS as readonly string[]).includes(params.get("kind") ?? "") ? (params.get("kind") as IssueKind) : null;
  const selectedId = params.get("request");
  const canMark = canChange(me, "prior_auth");

  useEffect(() => {
    if (token) getBatch(token, batchId).then(setBatch).catch(setError);
  }, [token, batchId]);

  const load = useCallback(async () => {
    if (!token) return;
    try {
      setPage(await getWorklist(token, batchId, { lang, kind, q: query, open_only: openOnly, page: pageNo, page_size: PAGE_SIZE }));
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [token, batchId, lang, kind, query, openOnly, pageNo]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const id = window.setTimeout(() => { setQuery(q); setPageNo(1); }, 250);
    return () => window.clearTimeout(id);
  }, [q]);

  const requests = page?.requests ?? [];
  const selected = useMemo(() => requests.find((r) => r.request_id === selectedId) ?? requests[0] ?? null, [requests, selectedId]);
  const select = (id: string) => {
    setParams((p) => { const n = new URLSearchParams(p); n.set("request", id); return n; });
    if (window.innerWidth <= 1000) window.requestAnimationFrame(() => {
      const detail = document.querySelector<HTMLElement>(".request-detail");
      detail?.focus({ preventScroll: true });
      detail?.scrollIntoView({ block: "start" });
    });
  };
  const setKind = (k: IssueKind | null) => {
    setPageNo(1);
    setParams((p) => { const n = new URLSearchParams(p); if (k) n.set("kind", k); else n.delete("kind"); n.delete("request"); return n; });
  };
  const index = selected ? requests.indexOf(selected) : -1;
  const next = index >= 0 && index + 1 < requests.length ? () => select(requests[index + 1].request_id) : null;

  const onMark = async (issue: Issue, status: "done" | "dismissed" | "open", reason?: DismissReason) => {
    if (!token || !selected) return;
    try {
      await markIssue(token, batchId, issue, selected.request_id, status, reason);
      await load();
    } catch (e) {
      setError(e);
    }
  };
  const download = async () => {
    if (!token) return;
    try {
      const { blob, filename } = await downloadBatchResult(token, batchId);
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: filename });
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e);
    }
  };

  const summary = page?.summary;
  return (
    <section aria-labelledby="wl-h" className="worklist">
      <nav className="crumbs small" aria-label={t("worklist.crumbs")}>
        <Link to="/prior-auth">{t("svc.prior_auth.view.overview")}</Link> <span aria-hidden="true">/</span>{" "}
        <Link to={`/batches/${encodeURIComponent(batchId)}`}><Ltr>{batch?.filename ?? batchId}</Ltr></Link>
      </nav>
      <div className="worklist-head">
        <div>
          <h2 id="wl-h" className="view-title">{t("nav.worklist")}</h2>
          {summary && (
            <p className="lede">
              {t("worklist.lede", { n: fmt.num(summary.requests), amount: fmt.amount(summary.at_risk) })}
            </p>
          )}
        </div>
        <div className="worklist-progress">
          {summary && (
            <span className="progress-text">
              {t("worklist.progress", { done: fmt.num(summary.corrected), total: fmt.num(summary.requests) })}
            </span>
          )}
          <button type="button" className="btn" onClick={() => void download()}><Icon name="download" />{t("worklist.download")}</button>
        </div>
      </div>
      <ErrorBanner message={error ? errorMessage(error, t) : null} />

      {summary && (
        <div className="worklist-filters">
          <div className="kind-chips" role="group" aria-label={t("worklist.kinds")}>
            <button type="button" className={kind === null ? "kind-chip is-on" : "kind-chip"} aria-pressed={kind === null} onClick={() => setKind(null)}>
              {t("worklist.allKinds")} <Ltr>{fmt.num(summary.requests)}</Ltr>
            </button>
            {ISSUE_KINDS.filter((k) => summary.by_kind[k] > 0).map((k) => (
              <button key={k} type="button" className={kind === k ? "kind-chip is-on" : "kind-chip"} aria-pressed={kind === k} onClick={() => setKind(k)}>
                {enumLabel(t, "kind", k)} <Ltr>{fmt.num(summary.by_kind[k])}</Ltr>
              </button>
            ))}
          </div>
          <div className="worklist-search">
            <label className="sr-only" htmlFor="wl-q">{t("worklist.search")}</label>
            <input id="wl-q" type="search" value={q} placeholder={t("worklist.search")} onChange={(e) => setQ(e.target.value)} />
            <label className="check">
              <input type="checkbox" checked={openOnly} onChange={(e) => { setOpenOnly(e.target.checked); setPageNo(1); }} />
              {t("worklist.openOnly")}
            </label>
          </div>
        </div>
      )}

      {!page && !error && <Spinner label={t("common.loading")} />}
      {page && requests.length === 0 && <p className="empty-note">{t("worklist.empty")}</p>}
      {page && requests.length > 0 && (
        <div className="worklist-body">
          <div className="request-list-wrap">
            <p className="muted small">{t("worklist.sorted", { shown: fmt.num(requests.length), total: fmt.num(page.total) })}</p>
            <ul className="request-list">
              {requests.map((r) => (
                <li key={r.request_id}>
                  <button type="button" className={`request-item${selected?.request_id === r.request_id ? " is-selected" : ""}${r.corrected ? " is-corrected" : ""}`}
                    aria-current={selected?.request_id === r.request_id ? "true" : undefined} onClick={() => select(r.request_id)}>
                    <RiskDot risk={r.risk} />
                    <span className="request-item-main">
                      <span className="request-item-top">{t("worklist.request")} <Ltr>{r.request_id}</Ltr>{r.corrected ? <span className="pill mark-done">{t("worklist.corrected")}</span> : null}</span>
                      <span className="request-item-title">{r.issues[0]?.title}{r.issues.length > 1 ? <span className="pill more-pill">{t("worklist.more", { n: r.issues.length - 1 })}</span> : null}</span>
                      <span className="muted small">{[r.payer, r.department].filter(Boolean).map((x, i) => <span key={i}>{i ? " · " : ""}<bdi>{x}</bdi></span>)}</span>
                    </span>
                    <span className="request-item-amount"><Ltr>{fmt.amount(r.risk === "skip" ? r.amount : r.at_risk)}</Ltr></span>
                  </button>
                </li>
              ))}
            </ul>
            {page.total > PAGE_SIZE && (
              <div className="pager">
                <button type="button" className="btn" disabled={pageNo <= 1} onClick={() => setPageNo((n) => n - 1)}>{t("worklist.prev")}</button>
                <span className="small"><Ltr>{pageNo} / {Math.ceil(page.total / PAGE_SIZE)}</Ltr></span>
                <button type="button" className="btn" disabled={pageNo * PAGE_SIZE >= page.total} onClick={() => setPageNo((n) => n + 1)}>{t("worklist.nextPage")}</button>
              </div>
            )}
          </div>
          {selected && <RequestDetail request={selected} canMark={canMark} onMark={onMark} onNext={next} />}
        </div>
      )}
    </section>
  );
}

/** The correction list of one checked file: requests to fix before sending, the most money at risk first. */
export function WorklistPage() {
  const { id } = useParams();
  return id ? <Worklist batchId={id} /> : <LatestRedirect />;
}
