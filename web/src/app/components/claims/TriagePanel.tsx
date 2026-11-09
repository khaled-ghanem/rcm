import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link, useSearchParams } from "react-router-dom";
import {
  decideLines, downloadSheet, downloadTriage, getBenefits, getNeeds, getTriage,
  type DrawerRow, type LineFilters, type PaperReading, type Queue, type Sort, type TriageLine,
  type TriagePage, type View,
} from "../../../shared/api/claims";
import { errorMessage, saveBlob } from "../../../shared/api/client";
import { putMyDepartments } from "../../../shared/api/desk";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useNameIn, useT, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { IntakeCard } from "../Intake";
import { BacktestBox } from "./BacktestBox";
import { BulkDrop } from "./BulkDrop";
import { CoverageStrip } from "./CoverageStrip";
import { RoundSheet } from "./RoundSheet";
import { ClaimsFileDrop } from "./ClaimsFileDrop";
import { NeedsStrip } from "./NeedsStrip";
import { RowDeadline } from "./Deadline";
import { PackageDrawer } from "./PackageDrawer";
import { TriageDrawer } from "./TriageDrawer";

const PAGE_SIZE = 25;
/** What each queue shows, in the order a person works it (docs/recovery_change_plan.md C22). */
const VIEWS_OF: Record<Queue, View[]> = {
  specialist: ["ready", "document", "writeoff", "patient", "review", "done"],
  // the claims physician's three lanes (C41): approve in ten seconds, the doctors' questions, the escalation bar
  physician: ["ready", "document", "review", "escalation", "done"],
};
/** Views whose lines are decided, not answered: they show where the denial started instead of a deadline (#13). */
const DECIDING: View[] = ["writeoff", "patient", "done"];

/** Small per-browser preferences (the queue list shown, its sections open); never needed for the page to work. */
function readPref(key: string, fallback: string): string {
  try { return window.localStorage.getItem(key) ?? fallback; } catch { return fallback; }
}
function writePref(key: string, value: string) {
  try { window.localStorage.setItem(key, value); } catch { /* private window: the choice lasts this visit only */ }
}

const sameLine = (a: TriageLine, b: TriageLine) => a.claim_ref === b.claim_ref && a.item_seq === b.item_seq;
const opensReply = (line: TriageLine) => line.queue === "specialist" && (line.bucket === "ready" || line.action === "correct");

/** The claim's package as the package drawer needs it, from one of its lines. */
const packageRow = (l: TriageLine): DrawerRow => ({
  focus_item: l.item_seq,
  denial_meaning: { en: l.meaning_en, ar: l.meaning_ar },
  claim_ref: l.claim_ref, payer: l.payer, payer_ar: l.payer_ar, denied_items: l.claim_lines, at_stake: l.claim_at_stake,
  deadline: l.deadline, deadline_info: l.deadline_info, payer_due: l.payer_due, package: l.package ? { id: l.package.id } : null,
});

/**
 * Denial Recovery's workspace (docs/recovery_two_stage.md, docs/recovery_change_plan.md), in two steps. 1: the denied
 * claims file. 2: two queues, the rejections & coding specialist's and the claims physician's; in each the lines by what
 * they need, most money likely back today first (or by any column), with the write-off basket, patient accounts and the
 * small lines worked in batch.
 */
export function TriagePanel({ canEdit, canApprove = canEdit }: { canEdit: boolean; canApprove?: boolean }) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const nameIn = useNameIn();
  const fmt = useFmt();
  const [data, setData] = useState<TriagePage | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const requestId = useRef(0);
  const [queue, setQueue] = useState<Queue>("specialist");
  const [view, setView] = useState<View>("ready");
  const [payer, setPayer] = useState("");
  const [mine, setMine] = useState(false);
  const [params] = useSearchParams();
  const [query, setQuery] = useState(() => params.get("q") ?? "");  // the test cases' "show" opens the list on a claim
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<{ by: Sort; desc?: boolean }>({ by: "priority" });
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<{ line: TriageLine; paper: boolean } | null>(null);
  const [pkg, setPkg] = useState<DrawerRow | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pane, setPane] = useState<"lines" | "requests" | "drop" | "file">("lines");  // what the main area shows
  const [requests, setRequests] = useState(0);  // what other departments can unlock, and the payers' tables to ask for
  const [cursor, setCursor] = useState(0);  // the row the keyboard is on
  const [navOpen, setNavOpen] = useState(() => readPref("rcm.triNav", "1") === "1");  // the queue list, shown or hidden
  const [groups, setGroups] = useState<Record<string, boolean>>(() => {  // each section of the list opens and closes
    try { return JSON.parse(readPref("rcm.triGroups", "{}")) as Record<string, boolean>; } catch { return {}; }
  });
  const [slot, setSlot] = useState<HTMLElement | null>(null);  // the page header's actions (ServicePage compact)
  useEffect(() => setSlot(document.getElementById("svc-actions")), []);
  const toggleNav = () => setNavOpen((o) => { writePref("rcm.triNav", o ? "0" : "1"); return !o; });
  const toggleGroup = (key: string, now: boolean) => setGroups((g) => {
    const next = { ...g, [key]: !now };
    writePref("rcm.triGroups", JSON.stringify(next));
    return next;
  });
  const roleQueue = useRef(false);
  useEffect(() => setCursor(0), [queue, view, payer, q, mine, page]);

  useEffect(() => {
    const id = window.setTimeout(() => { setQ(query.trim()); setPage(1); }, 300);
    return () => window.clearTimeout(id);
  }, [query]);

  const filters: LineFilters = { queue, view, payer: payer || undefined, q: q || undefined, mine: mine || undefined };
  const order = sort.desc === undefined ? undefined : sort.desc ? "desc" as const : "asc" as const;

  const load = useCallback(() => {
    if (!token) return;
    const id = ++requestId.current;
    setLoading(true);
    getTriage(token, { queue, view, payer: payer || undefined, q: q || undefined, mine: mine || undefined, sort: sort.by,
      order: sort.desc === undefined ? undefined : sort.desc ? "desc" : "asc", limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE })
      .then((r) => {
        if (id !== requestId.current) return;
        setData(r);
        setOpen((o) => (o ? { ...o, line: r.lines.find((x) => sameLine(x, o.line)) ?? o.line } : o));
        setError(null);
      })
      .catch((e) => { if (id === requestId.current) setError(e); })
      .finally(() => { if (id === requestId.current) setLoading(false); });
  }, [token, queue, view, payer, q, mine, sort, page]);
  useEffect(() => { load(); return () => { requestId.current += 1; }; }, [load]);

  useEffect(() => {  // the count on "Requests": the needs packets and the payers whose table of benefits is worth asking
    if (!token || !data?.summary) return;
    Promise.all([getNeeds(token), getBenefits(token)])
      .then(([n, b]) => setRequests(n.packets.length + b.needed.length)).catch(() => setRequests(0));
  }, [token, data?.summary]);

  useEffect(() => {  // a person who decides only the physician's desk opens on it (C8); once, then their choice stands
    if (roleQueue.current || !data?.desks) return;
    roleQueue.current = true;
    if (data.desks.includes("physician") && !data.desks.includes("specialist")) {
      setQueue("physician");
      setView("document");
    }
  }, [data?.desks]);

  useEffect(() => {  // J / K or the arrows move between rows, Enter opens one; with a line open, J / K show the next
    const onKey = (e: globalThis.KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.altKey || e.ctrlKey || e.metaKey || pkg || loading || pane !== "lines" || !data?.lines.length) return;
      if (el && (el.closest("input, textarea, select, [contenteditable=true]") || (el.closest(".drawer") && !open))) return;
      const n = data.lines.length;
      const next = e.key === "j" || (!open && e.key === "ArrowDown");
      const prev = e.key === "k" || (!open && e.key === "ArrowUp");
      if (next || prev) {
        e.preventDefault();
        const i = Math.max(0, Math.min(n - 1, cursor + (next ? 1 : -1)));
        setCursor(i);
        if (open && !pkg) setOpen({ line: data.lines[i], paper: false });
        document.querySelectorAll<HTMLElement>('[data-testid="tri-row"]')[i]?.scrollIntoView?.({ block: "nearest" });
      } else if (e.key === "Enter" && !open && !pkg && pane === "lines" && !el?.closest("button, a")) {
        e.preventDefault();
        const line = data.lines[Math.min(cursor, n - 1)];
        if (opensReply(line)) setPkg(packageRow(line));
        else setOpen({ line, paper: line.bucket === "document" });
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [data, cursor, open, pkg, pane, loading]);

  function onRead(line: TriageLine, reading: PaperReading) {
    const update = (x: TriageLine) => (sameLine(x, line) ? { ...x, resolution: reading } : x);
    setData((d) => (d ? { ...d, lines: d.lines.map(update) } : d));
    setOpen((o) => (o ? { ...o, line: update(o.line) } : o));
    if (reading.stored) load(); // kept: the line may have moved to "ready"
  }

  async function run(name: string, call: () => Promise<{ done?: number; prepared?: number; approved?: number; skipped: number }>) {
    setBusy(name);
    setNotice(null);
    try {
      const r = await call();
      setNotice(t("tri.batch.result", { done: fmt.num(r.done ?? r.prepared ?? r.approved ?? 0), skipped: fmt.num(r.skipped) }));
      load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function exportBook() {
    if (!token) return;
    setBusy("export");
    try {
      const { blob, filename } = await downloadTriage(token, lang, { queue, view, payer: payer || undefined, q: q || undefined,
        mine: mine || undefined, sort: sort.by, order });
      saveBlob(blob, filename);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function saveDepartments(list: string[]) {
    if (!token) return;
    try {
      const r = await putMyDepartments(token, list.length ? list : null);
      setData((d) => (d ? { ...d, my_departments: r.departments } : d));
      setMine(Boolean(r.departments));
      setPage(1);
    } catch (e) {
      setError(e);
    }
  }

  async function directorReport() {
    if (!token) return;
    setBusy("report");
    try {
      const r = await downloadSheet(token, "/v1/recovery/queries.xlsx", lang, "doctor_questions.xlsx");
      saveBlob(r.blob, r.filename);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  if (data === null && error == null) return <Spinner label={t("common.loading")} />;
  const summary = data?.summary;
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));
  const current = Math.min(page, pages);
  const owners = Object.entries(summary?.close_owners ?? {});
  const hasData = (summary?.items ?? 0) > 0;
  const cell = (qu: Queue, v: View) => (v === "escalation" ? (qu === "physician" ? summary?.escalation : undefined)
    : summary?.queues?.[qu]?.[v]) ?? { items: 0, at_stake: 0, expected: 0 };
  // who decides what (C8): the server says which desks this person decides
  const decides = (qu: Queue) => (data?.desks ?? (canApprove ? ["specialist", "physician"] : [])).includes(qu);
  const nextStep = (l: TriageLine) => {
    if (l.state) return enumLabel(t, "tri.decided", l.state.state);
    if (l.query?.state === "open") return t(l.query.overdue ? "tri.query.overdue" : "tri.query.open", { h: fmt.num(Math.round(l.query.hours_open)) });
    if (l.query?.state === "answered") return t("tri.query.answered");
    if (l.resolution) return t(l.resolution.sufficient ? "tri.result.enough" : "tri.result.notEnough");
    if (l.bucket === "document" && l.request) return lang === "ar" ? l.request.label_ar : l.request.label_en;
    if (l.bucket === "review") return t("tri.bucket.review");
    return enumLabel(t, "tri.pathway", l.pathway);
  };
  // a queue opens on its first view with lines in it (an empty "ready" first would hide the work)
  const pickQueue = (qu: Queue) => {
    setQueue(qu);
    setView(VIEWS_OF[qu].find((v) => v !== "done" && cell(qu, v).items > 0) ?? VIEWS_OF[qu][0]);
    setPage(1);
    setNotice(null);
  };
  const pickView = (v: View) => { setView(v); setPage(1); setNotice(null); };
  const viewLabel = (v: View) => t((queue === "physician" && (v === "ready" || v === "document")
    ? `tri.view.physician.${v}` : `tri.view.${v}`) as MsgKey);
  const deciding = DECIDING.includes(view);
  const sortBy = (by: Sort) => { setSort((s) => (s.by === by ? { by, desc: !(s.desc ?? true) } : { by })); setPage(1); };
  const ariaSort = (by: Sort) => (sort.by !== by ? "none" as const
    : (sort.desc ?? !["deadline", "payer", "code", "claim"].includes(by)) ? "descending" as const : "ascending" as const);
  const SortHead = ({ by, label, num }: { by: Sort; label: string; num?: boolean }) => (
    <th className={num ? "num" : undefined} aria-sort={ariaSort(by)}>
      <button type="button" className="th-sort" onClick={() => sortBy(by)} title={t("tri.sortBy", { col: label })} data-testid={`tri-sort-${by}`}>
        {label}{sort.by === by && <span aria-hidden="true"> {ariaSort(by) === "descending" ? "↓" : "↑"}</span>}
      </button>
    </th>
  );
  const loaded = { lines: fmt.num(summary?.items ?? 0), claims: fmt.num(summary?.claims ?? 0) };
  const here = cell(queue, view);
  const basis = (l: TriageLine) => t(`tri.basis.${l.basis}` as MsgKey);

  const intake = data?.synthetic ? (
    <div className="intake-demo">
      <p><Icon name="info" size={16} /> {t("intake.rec.demo")}</p>
    </div>
  ) : !canEdit ? <p className="muted">{t("up.viewer")}</p> : (
    <>
      <ClaimsFileDrop table="claims" fhir replaceable={hasData} title={t("intake.rec.drop")} hint={t("intake.rec.formats")}
        onLoaded={() => { setPane("lines"); pickQueue("specialist"); load(); }} />
      <Disclosure title={t("intake.rec.more")} icon="folder" testId="tri-more-files">
        <p className="muted small">{t("intake.rec.moreLede")}</p>
        <div className="intake-pair">
          <div>
            <h3 className="intake-sub">{t("up.type.approvals")}</h3>
            <ClaimsFileDrop table="approvals" compact onLoaded={load} />
          </div>
          <div>
            <h3 className="intake-sub">{t("up.type.coverage")}</h3>
            <ClaimsFileDrop table="coverage" compact onLoaded={load} />
          </div>
          <div>
            <h3 className="intake-sub">{t("up.type.responses")}</h3>
            <ClaimsFileDrop table="responses" compact onLoaded={load} hint={t("up.responsesHint")} />
          </div>
        </div>
      </Disclosure>
      <Disclosure title={t("backtest.title")} icon="chart" testId="tri-backtest">
        <BacktestBox />
      </Disclosure>
    </>
  );
  const desks: Queue[] = ["specialist", "physician"];
  const choose = (qu: Queue, v: View) => { setPane("lines"); setQueue(qu); pickView(v); };
  const myPayers = queue === "physician" ? (
    <MyPayers payers={data?.departments ?? []} mine={data?.my_departments ?? null} on={mine} kind="departments"
      onToggle={(v) => { setMine(v); setPage(1); }} onSave={(l) => void saveDepartments(l)} />
  ) : null;
  const paneHead = (title: string) => (
    <div className="tri-pane-head">
      <button type="button" className="link-btn" onClick={() => setPane("lines")} data-testid="tri-pane-back">
        <Icon name="back" size={15} flip />{t("tri.pane.back")}</button>
      <h3>{title}</h3>
    </div>
  );
  return (
    <section className="recovery-workspace" aria-labelledby="tri-h" data-testid="triage">
      <header className="recovery-intro">
        <div><p className="workspace-eyebrow">{t("ux.recovery.eyebrow")}</p><h2 id="tri-h" className="view-title">{t("ux.recovery.title")}</h2><p className="lede">{t("ux.recovery.lede")}</p></div>
        <Link className="workspace-next" to="/recovery/queue">{t("ux.recovery.toFollowup")}<Icon name="back" size={16} flip /></Link>
      </header>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {error != null && !data && !loading && <button type="button" className="btn" onClick={load}>{t("lines.retry")}</button>}

      {summary && !hasData && (
        <IntakeCard step="1" title={t("intake.rec.title")} lede={t("intake.rec.lede")} hasData={hasData} template="claims"
          testId="tri-intake" summary={t(data?.synthetic ? "intake.rec.demoLoaded" : "intake.rec.loaded", loaded)}>
          {intake}
        </IntakeCard>
      )}

      {summary && data && hasData && (
        <div className={`tri-layout${navOpen ? "" : " nav-hidden"}`}>
          {navOpen && <nav className="tri-nav" aria-label={t("tri.queue.label")} data-testid="tri-queues">
            {desks.map((qu) => {
              const isOpen = qu === queue;
              const open_ = VIEWS_OF[qu].filter((v) => v !== "done" && v !== "escalation").reduce((n, v) => n + cell(qu, v).items, 0);
              return (
              <div key={qu} className={`tri-nav-group${isOpen ? " is-open" : ""}`} data-testid={`tri-queue-${qu}`}>
                {desks.length > 1 && (
                  <button type="button" className="tri-nav-head" aria-expanded={isOpen} onClick={() => { setPane("lines"); pickQueue(qu); }} data-testid={`tri-group-${qu}`}>
                    <Icon name="chevron" size={13} /><span>{enumLabel(t, "tri.queue", qu)}</span>
                    <span className="tri-nav-count"><Ltr>{fmt.num(open_)}</Ltr></span>
                  </button>
                )}
                {isOpen && <ul role="list" data-testid={queue === qu ? "tri-tabs" : undefined}>
                  {VIEWS_OF[qu].filter((v) => cell(qu, v).items > 0 || (queue === qu && v === view) || v === "ready").map((v) => {
                    const on = pane === "lines" && queue === qu && view === v;
                    return (
                      <li key={v}>
                        <button type="button" className={`tri-nav-item is-${v}${on ? " is-on" : ""}`} aria-current={on ? "page" : undefined}
                          onClick={() => choose(qu, v)} data-testid={queue === qu ? `tri-tab-${v}` : `tri-nav-${qu}-${v}`}>
                          <span>{t((qu === "physician" && (v === "ready" || v === "document") ? `tri.view.physician.${v}` : `tri.view.${v}`) as MsgKey)}</span>
                          <span className="tri-nav-count"><Ltr>{fmt.num(cell(qu, v).items)}</Ltr></span>
                        </button>
                      </li>
                    );
                  })}
                </ul>}
              </div>
              );
            })}
            <div className={`tri-nav-group${groups.others ?? false ? " is-open" : ""}`}>
              <button type="button" className="tri-nav-head" aria-expanded={groups.others ?? false} onClick={() => toggleGroup("others", groups.others ?? false)} data-testid="tri-group-others">
                <Icon name="chevron" size={13} /><span>{t("tri.nav.others")}</span>
                {!(groups.others ?? false) && requests > 0 && <span className="tri-nav-count is-due"><Ltr>{fmt.num(requests)}</Ltr></span>}
              </button>
              {(groups.others ?? false) && <ul role="list">
                <li>
                  <button type="button" className={`tri-nav-item${pane === "requests" ? " is-on" : ""}`} aria-current={pane === "requests" ? "page" : undefined}
                    onClick={() => setPane("requests")} data-testid="tri-requests">
                    <span>{t("tri.requests")}</span>
                    {requests > 0 && <span className="tri-nav-count is-due"><Ltr>{fmt.num(requests)}</Ltr></span>}
                  </button>
                </li>
                {canEdit && summary.buckets.document.items > 0 && (
                  <li>
                    <button type="button" className={`tri-nav-item${pane === "drop" ? " is-on" : ""}`} aria-current={pane === "drop" ? "page" : undefined}
                      onClick={() => setPane("drop")} data-testid="tri-drop"><span>{t("tri.dropPapers")}</span></button>
                  </li>
                )}
              </ul>}
            </div>
          </nav>}

          {(() => {
            const actions = (
              <div className="tri-page-actions" data-testid="tri-ribbon">
                <button type="button" className="btn btn-sm" disabled={busy != null || loading || data.total === 0} onClick={() => void exportBook()}
                  title={t("tri.menu.exportHint")} data-testid="tri-export"><Icon name="download" size={15} />{t("tri.export")}</button>
                {canEdit && <button type="button" className="btn btn-sm" onClick={() => setPane("file")} data-testid="tri-file"><Icon name="upload" size={15} />{t("tri.newFile")}</button>}
              </div>
            );
            return slot ? createPortal(actions, slot) : actions;
          })()}
          <div className="tri-main">
            <section className="recovery-work-guide" aria-label={t("quality.work.steps")}>
              <ol>{(["quality.work.step1", "quality.work.step2", "quality.work.step3"] as const).map((key) => <li key={key}>{t(key)}</li>)}</ol>
              <p>{t("quality.work.hint")}</p>
            </section>
            {pane === "lines" && (
              <>
                <div className="tri-toolbar" data-testid="tri-filters">
                  <div className="tri-title">
                    <button type="button" className="btn btn-sm btn-icon tri-nav-toggle" aria-pressed={navOpen} onClick={toggleNav}
                      aria-label={t(navOpen ? "tri.nav.hide" : "tri.nav.show")} title={t(navOpen ? "tri.nav.hide" : "tri.nav.show")} data-testid="tri-nav-toggle">
                      <Icon name="sidebar" size={17} /></button>
                    <h3>{viewLabel(view)}</h3>
                    <span className="muted" data-testid="tri-count-head">{t("tri.viewTotal", { n: fmt.num(data.total), amount: fmt.amount(here.at_stake) })}</span>
                    {data.synthetic && <span className="badge small" data-testid="tri-synthetic">{t("tri.demoData")}</span>}
                  </div>
                  <div className="tri-tools">
                    <label className="field tri-search">
                      <span className="sr-only">{t("tri.filter.search")}</span>
                      <input type="search" value={query} aria-label={t("tri.filter.search")} placeholder={t("tri.filter.searchHint")} dir="auto" onChange={(e) => setQuery(e.target.value)} />
                    </label>
                    <label className="field">
                      <span className="sr-only">{t("tri.filter.payer")}</span>
                      <select value={payer} aria-label={t("tri.filter.payer")} onChange={(e) => { setPayer(e.target.value); setPage(1); }}>
                        <option value="">{t("tri.filter.allPayers")}</option>
                        {data.payers.map((p) => <option key={p} value={p} dir="auto">{p}</option>)}
                      </select>
                    </label>
                    {myPayers}
                  </div>
                </div>
                {summary.papers && (summary.papers.specialist.items > 0 || summary.papers.physician.items > 0) && <details className="workspace-support">
                  <summary>{t("papers.title")}<span className="muted">{fmt.num(summary.papers.specialist.items + summary.papers.physician.items)}</span></summary>
                  <div className="papers-summary">{(["specialist", "physician"] as const).map((qu) => <button key={qu} type="button" className="link-btn" onClick={() => choose(qu, "document")}>{t(qu === "physician" ? "papers.clinical" : "papers.admin", { n: summary.papers?.[qu].items ?? 0, claims: summary.papers?.[qu].claims ?? 0 })}</button>)}</div>
                </details>}
                <p className="muted small tri-hint">{t((queue === "physician" && (view === "ready" || view === "document") ? `tri.viewHint.physician.${view}` : `tri.viewHint.${view}`) as MsgKey)}</p>

                {view === "escalation" && (
                  <div className="batch-bar" data-testid="tri-escalation">
                    <p>{t("tri.escalation.lede", { n: fmt.num(cell("physician", "escalation").items), overdue: fmt.num(summary.escalation?.overdue ?? 0) })}</p>
                    <button type="button" className="btn" disabled={busy != null} onClick={() => void directorReport()} data-testid="tri-director">
                      <Icon name="download" size={16} />{t("tri.escalation.report")}
                    </button>
                  </div>
                )}
                {notice && <p className="ok-note" role="status" data-testid="tri-notice">{notice}</p>}
                <BatchBar view={view} cell={here} canApprove={decides(queue)} busy={busy ?? (loading || error != null ? "loading" : null)}
                  onWriteOff={() => token && void run("writeoff", () => decideLines(token, "writeoff", { filters }))}
                  onPatient={() => token && void run("patient", () => decideLines(token, "patient", { filters }))} />
          {error != null && !loading ? <button type="button" className="btn" onClick={load}>{t("lines.retry")}</button> : loading ? <div className="workspace-loading"><Spinner label={t("common.loading")} /></div> : data.lines.length === 0 ? <div className="workspace-empty" role="status"><Icon name="review" size={26} /><h4>{t("tri.none")}</h4><p>{t(query || payer || mine ? "ux.empty.filtered" : "ux.empty.queue")}</p>{(query || payer || mine) ? <button type="button" className="btn" onClick={() => { setQuery(""); setQ(""); setPayer(""); setMine(false); setPage(1); }}>{t("ux.filters.reset")}</button> : <Link to="/recovery/queue">{t("ux.recovery.toFollowup")}</Link>}</div> : (
            <div className="table-wrap recovery-table-wrap">
              <table className="wl-table tri-table" data-testid="tri-table">
                <thead>
                  <tr>
                    <SortHead by="claim" label={t("tri.col.line")} />
                    <SortHead by="payer" label={t("tri.col.payerReason")} />
                    <th className="num" aria-sort={ariaSort("amount")}>
                      <button type="button" className="th-sort" onClick={() => sortBy("amount")} data-testid="tri-sort-amount">
                        {t("tri.col.amount")}{sort.by === "amount" && <span aria-hidden="true"> {ariaSort("amount") === "descending" ? "↓" : "↑"}</span>}</button>
                    </th>
                    {deciding ? <th>{t("tri.facts.owner")}</th> : (
                      <th aria-sort={ariaSort("deadline")}>
                        <button type="button" className="th-sort" onClick={() => sortBy("deadline")} data-testid="tri-sort-deadline">
                          {t("tri.col.deadline")}{sort.by === "deadline" && <span aria-hidden="true"> {ariaSort("deadline") === "descending" ? "↓" : "↑"}</span>}</button>
                      </th>
                    )}
                    <th>{t("tri.col.next")}</th>
                    <th className="tri-act-col"><span className="sr-only">{t("tri.col.action")}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {data.lines.map((l, i) => (
                    <tr key={`${l.claim_ref}|${l.item_seq}`} data-line={`${l.claim_ref}|${l.item_seq}`} data-testid="tri-row"
                      className={[open && sameLine(open.line, l) ? "is-current" : "", i === cursor ? "is-cursor" : ""].join(" ").trim() || undefined}
                      onClick={(e) => { if (!(e.target as HTMLElement).closest("button, a, input, select, details")) { setCursor(i); if (opensReply(l)) setPkg(packageRow(l)); else setOpen({ line: l, paper: l.bucket === "document" }); } }}>
                      <td data-label={t("tri.col.line")}>
                        <button type="button" className="link-btn" onClick={() => { setCursor(i); if (opensReply(l)) setPkg(packageRow(l)); else setOpen({ line: l, paper: false }); }}><Ltr>{l.claim_ref} · {l.item_seq}</Ltr></button>
                        {l.partly_paid && <span className="badge small" title={t("tri.partlyPaidHint")}>{t("tri.partlyPaid")}</span>}
                        <span className="tri-service" dir="auto" title={l.service_name || l.service_code}>{l.service_name || l.service_code}</span>
                      </td>
                      <td data-label={t("tri.col.payerReason")}>
                        <span dir="auto">{nameIn(l.payer, l.payer_ar)}</span>
                        <span className="tri-code" title={(lang === "ar" ? l.meaning_ar : l.meaning_en) ?? undefined}>
                          {l.code ? <><Ltr>{l.code}</Ltr>{l.code_source === "remark" && <span className="badge small" title={t("tri.derivedHint")}>{t("tri.derived")}</span>}</> : <span className="muted">{t("tri.noCode")}</span>}
                          {(lang === "ar" ? l.meaning_ar : l.meaning_en) && <span className="muted small tri-meaning" dir="auto"> {lang === "ar" ? l.meaning_ar : l.meaning_en}</span>}
                        </span>
                      </td>
                      <td className="num" data-label={t("tri.col.amount")}>
                        <Ltr>{fmt.amount(l.at_stake)}</Ltr>
                        {!deciding && <details className="recovery-estimate"><summary>{t("ux.estimate")}</summary><span className="muted small tri-expected" data-testid="tri-expected" title={basis(l)}>{t("tri.likely", { amount: fmt.amount(l.expected) })}{l.basis === "prior" && " *"}</span><small>{basis(l)}</small></details>}
                      </td>
                      <td className="tri-when-cell" data-label={deciding ? t("tri.facts.owner") : t("tri.col.deadline")}>
                        {deciding ? enumLabel(t, "tri.owner", l.owner) : <RowDeadline row={l} />}
                        {view === "escalation" && l.hours_left != null && <span className={`small${l.hours_left < 24 ? " overdue" : " muted"}`}> · {t("tri.hoursLeft", { h: fmt.num(Math.max(0, Math.round(l.hours_left))) })}</span>}
                      </td>
                      <td data-label={t("tri.col.next")}><span className={`tri-next tri-${l.bucket}${l.query?.overdue ? " is-overdue" : ""}`} dir="auto">{nextStep(l)}</span></td>
                      <td className="tri-act-col">
                        <RowAction line={l} canEdit={canEdit} canApprove={decides(l.queue)} busy={busy != null}
                          onOpen={(paper) => { setCursor(i); if (opensReply(l)) setPkg(packageRow(l)); else setOpen({ line: l, paper }); }} onPackage={() => { setPkg(packageRow(l)); }}
                          onReopen={() => token && void run("reopen", () => decideLines(token, "reopen", { lines: [{ claim_ref: l.claim_ref, item_seq: l.item_seq }] }))} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!deciding && data.lines.some((l) => l.basis === "prior") && <details className="workspace-support estimate-note"><summary>{t("ux.estimate.explained")}</summary><p className="muted small">{t("tri.basisNote")}</p></details>}
          {pages > 1 && (
            <nav className="pager" aria-label={t("rec.pager")}>
              <button type="button" className="btn" disabled={current <= 1} onClick={() => setPage(current - 1)}>{t("rec.prev")}</button>
              <span className="muted"><Ltr>{current} / {pages}</Ltr></span>
              <button type="button" className="btn" disabled={current >= pages} onClick={() => setPage(current + 1)}>{t("rec.next")}</button>
            </nav>
          )}

          {(view === "writeoff" || view === "done") && owners.length > 0 && (
            <Disclosure title={t("tri.owners.title")} icon="users" testId="tri-owners" defaultOpen>
              <p className="muted small">{t("tri.owners.lede")}</p>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>{t("tri.facts.owner")}</th><th className="num">{t("tri.col.lines")}</th><th className="num">{t("tri.col.amount")}</th></tr></thead>
                  <tbody>
                    {owners.map(([o, v]) => (
                      <tr key={o}><td>{enumLabel(t, "tri.owner", o)}</td><td className="num"><Ltr>{fmt.num(v?.items ?? 0)}</Ltr></td><td className="num"><Ltr>{fmt.amount(v?.at_stake ?? 0)}</Ltr></td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Disclosure>
          )}

              </>
            )}
            {pane === "requests" && (
              <section className="tri-pane" data-testid="tri-panel-requests">
                {paneHead(t("tri.panel.requests"))}
                <p className="muted small">{t("tri.panel.requestsLede")}</p>
                <NeedsStrip canEdit={canEdit} revision={data.summary} onChanged={load} />
                <CoverageStrip canEdit={canEdit} onChanged={load} />
                {canEdit && decides("physician") && <RoundSheet onDone={load} />}
                {requests === 0 && <p className="muted">{t("tri.panel.nothing")}</p>}
              </section>
            )}
            {pane === "drop" && (
              <section className="tri-pane" data-testid="tri-panel-drop">{paneHead(t("tri.panel.drop"))}<BulkDrop onDone={load} /></section>
            )}
            {pane === "file" && (
              <section className="tri-pane" data-testid="tri-panel-file">{paneHead(t("tri.panel.file"))}{intake}</section>
            )}
          </div>
        </div>
      )}

      {open && !pkg && (
        <TriageDrawer line={open.line} focusPaper={open.paper} canEdit={canEdit} onRead={onRead} onClose={() => setOpen(null)}
          output={data?.settings?.output ?? "portal"}
          onChanged={load} decides={decides(open.line.queue)}
          onOpenPackage={(l) => { setPkg(packageRow(l)); }} />
      )}
      {pkg && <PackageDrawer key={pkg.claim_ref} row={pkg} canEdit={canEdit} canApprove={Boolean(data?.desks?.length ?? canApprove)} fourEyes={data?.settings.four_eyes} autoPrepare
        onReviewLine={() => { const line = data?.lines.find((l) => l.claim_ref === pkg.claim_ref && l.item_seq === pkg.focus_item); if (line) { setPkg(null); setOpen({ line, paper: false }); } }}
        onApproved={() => { setPkg(null); setOpen(null); setNotice(t("reply.handoff")); load(); }}
        onChanged={load} onClose={() => { setPkg(null); setOpen(null); }} />}
    </section>
  );
}

/**
 * A small menu that opens under its button and closes on a click outside or Escape: the page's less frequent actions
 * and the batch of small lines live here instead of on the page (one row of tools above the table).
 */
function Menu({ label, icon, iconOnly = false, testId, children, active = false }: {
  label: string; icon?: "payer" | "building"; iconOnly?: boolean; testId?: string; children: ReactNode; active?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: globalThis.KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div className="menu" ref={ref} data-testid={testId}>
      <button type="button" className={`btn btn-sm${iconOnly ? " btn-icon" : ""}${active ? " is-active" : ""}`} aria-expanded={open}
        aria-haspopup="true" aria-label={iconOnly ? label : undefined} title={iconOnly ? label : undefined}
        onClick={() => setOpen((o) => !o)} data-testid={testId ? `${testId}-open` : undefined}>
        {icon && <Icon name={icon} size={16} />}{!iconOnly && <span>{label}</span>}{!iconOnly && <Icon name="chevron" size={12} />}
      </button>
      {open && <div className="menu-pop" onClick={(e) => { if ((e.target as HTMLElement).closest(".menu-item:not(label)")) setOpen(false); }}>{children}</div>}
    </div>
  );
}

/** The payer desks: a person keeps the payers they work, then one tick shows only those (a filter, not a permission). */
function MyPayers({ payers, mine, on, onToggle, onSave, kind = "payers" }: {
  payers: string[]; mine: string[] | null; on: boolean; onToggle: (v: boolean) => void; onSave: (list: string[]) => void;
  /** the payer desks, or a claims physician's departments (C8) */
  kind?: "payers" | "departments";
}) {
  const t = useT();
  const [picked, setPicked] = useState<string[]>(mine ?? []);
  useEffect(() => setPicked(mine ?? []), [mine]);
  const dept = kind === "departments";
  return (
    <Menu label={t(dept ? "tri.menu.mineDept" : "tri.menu.mine")} icon={dept ? "building" : "payer"} active={on}
      testId={dept ? "tri-mine-dept" : "tri-mine-edit"}>
      <div className="tri-mine" data-testid="tri-mine">
        <p className="muted small">{t(dept ? (mine?.length ? "tri.mineDept.edit" : "tri.mineDept.set") : mine?.length ? "tri.mine.edit" : "tri.mine.set")}</p>
        {mine && mine.length > 0 && (
          <label className="check"><input type="checkbox" checked={on} onChange={(e) => onToggle(e.target.checked)} data-testid="tri-mine-on" />
            {t(dept ? "tri.mineDept.only" : "tri.mine.only", { n: mine.length })}</label>
        )}
        <div className="tri-mine-list">
          {payers.map((p) => (
            <label key={p} className="check"><input type="checkbox" checked={picked.includes(p)}
              onChange={(e) => setPicked((x) => (e.target.checked ? [...x, p] : x.filter((y) => y !== p)))} /><span dir="auto">{p}</span></label>
          ))}
        </div>
        <button type="button" className="btn btn-sm btn-primary" onClick={() => onSave(picked)} data-testid="tri-mine-save">{t("tri.mine.save")}</button>
      </div>
    </Menu>
  );
}

/** One action for many lines in the views where it is the main work: approve the write-off basket, or send lines to
 * patient accounts. (The small lines' batch is a small inline action in the filter row.) */
function BatchBar({ view, cell, canApprove, busy, onWriteOff, onPatient }: {
  view: View; cell: { items: number; at_stake: number }; canApprove: boolean;
  busy: string | null; onWriteOff: () => void; onPatient: () => void;
}) {
  const t = useT();
  const fmt = useFmt();
  if (cell.items === 0) return null;
  const vars = { n: fmt.num(cell.items), amount: fmt.amount(cell.at_stake) };
  if (view === "writeoff" || view === "patient") {
    return (
      <div className="batch-bar" data-testid="tri-batch">
        <p>{t(view === "writeoff" ? "tri.batch.writeoffLede" : "tri.batch.patientLede", vars)}</p>
        {canApprove ? (
          <button type="button" className="btn btn-primary" disabled={busy != null} onClick={view === "writeoff" ? onWriteOff : onPatient}
            data-testid="tri-batch-decide">{t(view === "writeoff" ? "tri.batch.writeoff" : "tri.batch.patient", vars)}</button>
        ) : <span className="muted small">{t("tri.batch.approverOnly")}</span>}
      </div>
    );
  }
  return null;
}

/** The one action a row offers, by what the line needs: its letter or correction, its paper, a look, or undo. */
function RowAction({ line, canEdit, canApprove, busy, onOpen, onPackage, onReopen }: {
  line: TriageLine; canEdit: boolean; canApprove: boolean; busy: boolean; onOpen: (paper: boolean) => void;
  onPackage: () => void; onReopen: () => void;
}) {
  const t = useT();
  const label = t("tri.openLine", { claim: line.claim_ref, seq: line.item_seq });
  if (line.state) {
    return canApprove ? (
      <button type="button" className="btn btn-sm" disabled={busy} onClick={onReopen} aria-label={`${t("tri.batch.reopen")}: ${label}`} data-testid="tri-act">{t("tri.batch.reopen")}</button>
    ) : <span className="muted small">{enumLabel(t, "tri.decided", line.state.state)}</span>;
  }
  if (line.bucket === "ready" && canEdit) {
    return (
      <button type="button" className="btn btn-sm" onClick={onPackage} aria-label={`${t("tri.act.ready")}: ${label}`} data-testid="tri-act">
        <Icon name="letter" size={15} />{t("tri.act.ready")}
      </button>
    );
  }
  if (line.action === "correct" && canEdit) {
    return <button type="button" className="btn btn-sm" onClick={onPackage} aria-label={`${t("quality.correction.open")}: ${label}`} data-testid="tri-act"><Icon name="review" size={15} />{t("quality.correction.open")}</button>;
  }
  if (line.bucket === "document" && canEdit && !line.resolution?.sufficient) {
    return (
      <button type="button" className="btn btn-sm btn-paper" onClick={() => onOpen(true)} aria-label={`${t("tri.act.document")}: ${label}`} data-testid="tri-act">
        <Icon name="upload" size={15} />{t("tri.act.document")}
      </button>
    );
  }
  return (
    <button type="button" className="btn btn-sm" onClick={() => onOpen(false)} aria-label={label} data-testid="tri-act">{t("tri.open")}</button>
  );
}
