import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  batchLines, decideLines, downloadSheet, downloadTriage, getBenefits, getNeeds, getTriage, putMyPayers,
  type BenchCase, type DrawerRow, type LineFilters, type PaperReading, type Queue, type Sort, type TriageLine,
  type TriagePage, type View,
} from "../../../shared/api/claims";
import { errorMessage, saveBlob } from "../../../shared/api/client";
import { putMyDepartments } from "../../../shared/api/desk";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useNameIn, useT, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { DrawerShell } from "../DrawerShell";
import { IntakeCard } from "../Intake";
import { BacktestBox } from "./BacktestBox";
import { BenchPanel } from "./BenchPanel";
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
  physician: ["ready", "document", "escalation", "done"],
};
/** Views whose lines are decided, not answered: they show where the denial started instead of a deadline (#13). */
const DECIDING: View[] = ["writeoff", "patient", "done"];

const sameLine = (a: TriageLine, b: TriageLine) => a.claim_ref === b.claim_ref && a.item_seq === b.item_seq;

/** The claim's package as the package drawer needs it, from one of its lines. */
const packageRow = (l: TriageLine): DrawerRow => ({
  claim_ref: l.claim_ref, payer: l.payer, payer_ar: l.payer_ar, denied_items: l.claim_lines, at_stake: l.claim_at_stake,
  deadline: l.deadline, payer_due: l.payer_due, package: l.package ? { id: l.package.id } : null,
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
  const [queue, setQueue] = useState<Queue>("specialist");
  const [view, setView] = useState<View>("ready");
  const [payer, setPayer] = useState("");
  const [mine, setMine] = useState(false);
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<{ by: Sort; desc?: boolean }>({ by: "priority" });
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<{ line: TriageLine; paper: boolean } | null>(null);
  const [pkg, setPkg] = useState<DrawerRow | null>(null);
  const [pkgQueue, setPkgQueue] = useState<Queue>("specialist");
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [cases, setCases] = useState<BenchCase[]>([]); // the demo's test cases, for their sample papers
  const [panel, setPanel] = useState<null | "requests" | "drop" | "file">(null);  // the side panels of the action bar
  const [requests, setRequests] = useState(0);  // what other departments can unlock, and the payers' tables to ask for
  const [cursor, setCursor] = useState(0);  // the row the keyboard is on
  const roleQueue = useRef(false);

  useEffect(() => {
    const id = window.setTimeout(() => { setQ(query.trim()); setPage(1); }, 300);
    return () => window.clearTimeout(id);
  }, [query]);

  const filters: LineFilters = { queue, view, payer: payer || undefined, q: q || undefined, mine: mine || undefined };
  const order = sort.desc === undefined ? undefined : sort.desc ? "desc" as const : "asc" as const;

  const load = useCallback(() => {
    if (!token) return;
    getTriage(token, { queue, view, payer: payer || undefined, q: q || undefined, mine: mine || undefined, sort: sort.by,
      order: sort.desc === undefined ? undefined : sort.desc ? "desc" : "asc", limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE })
      .then((r) => {
        setData(r);
        setOpen((o) => (o ? { ...o, line: r.lines.find((x) => sameLine(x, o.line)) ?? o.line } : o));
        setError(null);
      })
      .catch((e) => setError(e));
  }, [token, queue, view, payer, q, mine, sort, page]);
  useEffect(load, [load]);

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
      if (e.altKey || e.ctrlKey || e.metaKey || !data?.lines.length) return;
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
      } else if (e.key === "Enter" && !open && !pkg && !panel && !el?.closest("button, a")) {
        e.preventDefault();
        setOpen({ line: data.lines[Math.min(cursor, n - 1)], paper: false });
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [data, cursor, open, pkg, panel]);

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

  async function saveMine(list: string[]) {
    if (!token) return;
    try {
      const r = await putMyPayers(token, list.length ? list : null);
      setData((d) => (d ? { ...d, my_payers: r.payers } : d));
      setMine(Boolean(r.payers));
      setPage(1);
    } catch (e) {
      setError(e);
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

  /** The demo: open a line that needs a paper at once, to try stage 2 with the sample papers. */
  async function trySample() {
    if (!token) return;
    try {
      const r = await getTriage(token, { queue: "physician", view: "document", limit: 1 });
      if (r.lines[0]) setOpen({ line: r.lines[0], paper: true });
    } catch (e) {
      setError(e);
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
  const queueOpen = (qu: Queue) => VIEWS_OF[qu].filter((v) => v !== "done" && v !== "escalation").reduce((n, v) => n + cell(qu, v).items, 0);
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
  const small = data?.settings?.small_sar ?? 150;
  const basis = (l: TriageLine) => t(`tri.basis.${l.basis}` as MsgKey);

  const intake = data?.synthetic ? (
    <div className="intake-demo">
      <p><Icon name="info" size={16} /> {t("intake.rec.demo")}</p>
    </div>
  ) : !canEdit ? <p className="muted">{t("up.viewer")}</p> : (
    <>
      <ClaimsFileDrop table="claims" fhir replaceable={hasData} title={t("intake.rec.drop")} hint={t("intake.rec.formats")}
        onLoaded={() => { setPanel(null); pickQueue("specialist"); load(); }} />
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
  const showQueues = (data?.desks ?? ["specialist", "physician"]).length > 1;
  const decideBoth = decides("specialist") && decides("physician");
  return (
    <section aria-labelledby="tri-h" data-testid="triage">
      <h2 id="tri-h" className="sr-only">{t("svc.recovery.view.triage")}</h2>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />

      {summary && !hasData && (
        <IntakeCard step="1" title={t("intake.rec.title")} lede={t("intake.rec.lede")} hasData={hasData} template="claims"
          testId="tri-intake" summary={t(data?.synthetic ? "intake.rec.demoLoaded" : "intake.rec.loaded", loaded)}>
          {intake}
        </IntakeCard>
      )}

      {summary && data && hasData && (
        <section className="tri-work" aria-labelledby="tri-work-h">
          <h2 id="tri-work-h" className="sr-only">{t("intake.rec.step2")}</h2>
          <div className="tri-top">
            <p className="tri-summary" data-testid="tri-kpis">
              {t("tri.summary", {
                denied: fmt.amount(summary.at_stake), lines: fmt.num(summary.items), claims: fmt.num(summary.claims),
                recoverable: fmt.amount(Math.max(0, summary.at_stake - summary.buckets.close.at_stake)),
              })}{" "}
              {t("tri.expectedLine", { amount: fmt.amount(summary.expected ?? 0) })}
              {data.synthetic && <span className="badge small tri-demo" data-testid="tri-synthetic">{t("tri.demoData")}</span>}
            </p>
            <div className="tri-ribbon" role="toolbar" aria-label={t("tri.ribbon")} data-testid="tri-ribbon">
              <button type="button" className={`btn btn-sm${requests > 0 ? " btn-primary" : ""}`} onClick={() => setPanel("requests")} data-testid="tri-requests">
                <Icon name="folder" size={15} />{t("tri.requests")}{requests > 0 && <span className="wl-count"><Ltr>{fmt.num(requests)}</Ltr></span>}
              </button>
              {canEdit && summary.buckets.document.items > 0 && (
                <button type="button" className="btn btn-sm" onClick={() => setPanel("drop")} data-testid="tri-drop"><Icon name="upload" size={15} />{t("tri.dropPapers")}</button>
              )}
              <button type="button" className="btn btn-sm" onClick={() => setPanel("file")} data-testid="tri-file"><Icon name="data" size={15} />{t("tri.newFile")}</button>
              <button type="button" className="btn btn-sm" disabled={busy != null || data.total === 0} onClick={() => void exportBook()} data-testid="tri-export">
                <Icon name="download" size={15} />{t("tri.export")}
              </button>
              {data.synthetic && (
                <button type="button" className="btn btn-sm" onClick={() => void trySample()} data-testid="tri-try-sample"><Icon name="play" size={15} />{t("intake.rec.trySample")}</button>
              )}
              <Link to="/recovery/cards" className="btn btn-sm btn-quiet" aria-label={t("tri.settings")} title={t("tri.settings")} data-testid="tri-settings">
                <Icon name="sliders" size={15} /><span className="tri-settings-label">{t("tri.settings")}</span>
              </Link>
            </div>
          </div>
          {summary.money && Object.values(summary.money).some((m) => m.lines > 0) && (
            <p className="muted small tri-money" data-testid="tri-money">
              {(["prepared", "submitted", "recovered", "written_off", "patient_collection", "lapsed"] as const)
                .filter((k) => (summary.money?.[k].lines ?? 0) > 0)
                .map((k) => t(`tri.money.${k}`, { amount: fmt.amount(summary.money![k].amount), n: fmt.num(summary.money![k].lines) }))
                .join(" · ")}
            </p>
          )}

          {showQueues && decideBoth && (
            <div className="segmented tri-queues" role="group" aria-label={t("tri.queue.label")} data-testid="tri-queues">
              {(["specialist", "physician"] as Queue[]).map((qu) => (
                <button key={qu} type="button" className={queue === qu ? "on" : ""} aria-pressed={queue === qu}
                  onClick={() => pickQueue(qu)} data-testid={`tri-queue-${qu}`}>
                  {enumLabel(t, "tri.queue", qu)} <span className="wl-count"><Ltr>{fmt.num(queueOpen(qu))}</Ltr></span>
                </button>
              ))}
            </div>
          )}

          <div className="wl-tabs" role="tablist" aria-label={enumLabel(t, "tri.queue", queue)} data-testid="tri-tabs">
            {VIEWS_OF[queue].filter((v) => cell(queue, v).items > 0 || v === view || v === "ready").map((v) => (
              <button key={v} type="button" role="tab" aria-selected={view === v} className={`wl-tab is-${v}`}
                onClick={() => pickView(v)} data-testid={`tri-tab-${v}`}>
                {viewLabel(v)}
                <span className="wl-count"><Ltr>{fmt.num(cell(queue, v).items)}</Ltr></span>
              </button>
            ))}
          </div>
          {view === "escalation" && (
            <div className="batch-bar" data-testid="tri-escalation">
              <p>{t("tri.escalation.lede", { n: fmt.num(cell("physician", "escalation").items), overdue: fmt.num(summary.escalation?.overdue ?? 0) })}</p>
              <button type="button" className="btn" disabled={busy != null} onClick={() => void directorReport()} data-testid="tri-director">
                <Icon name="download" size={16} />{t("tri.escalation.report")}
              </button>
            </div>
          )}

          <div className="filter-row tri-filters" data-testid="tri-filters">
            <label className="field">
              <span className="sr-only">{t("tri.filter.payer")}</span>
              <select value={payer} aria-label={t("tri.filter.payer")} onChange={(e) => { setPayer(e.target.value); setPage(1); }}>
                <option value="">{t("tri.filter.allPayers")}</option>
                {data.payers.map((p) => <option key={p} value={p} dir="auto">{p}</option>)}
              </select>
            </label>
            <label className="field grow">
              <span className="sr-only">{t("tri.filter.search")}</span>
              <input type="search" value={query} aria-label={t("tri.filter.search")} placeholder={t("tri.filter.searchHint")} dir="auto" onChange={(e) => setQuery(e.target.value)} />
            </label>
            {queue === "physician" ? (
              <MyPayers payers={data.departments ?? []} mine={data.my_departments ?? null} on={mine} kind="departments"
                onToggle={(v) => { setMine(v); setPage(1); }} onSave={(l) => void saveDepartments(l)} />
            ) : (
              <MyPayers payers={data.payers} mine={data.my_payers} on={mine} onToggle={(v) => { setMine(v); setPage(1); }} onSave={(l) => void saveMine(l)} />
            )}
          </div>

          {notice && <p className="ok-note" role="status" data-testid="tri-notice">{notice}</p>}
          <BatchBar view={view} queue={queue} cell={here} small={small} canEdit={canEdit} canApprove={decides(queue)} busy={busy}
            onWriteOff={() => token && void run("writeoff", () => decideLines(token, "writeoff", { filters }))}
            onPatient={() => token && void run("patient", () => decideLines(token, "patient", { filters }))}
            onPrepare={() => token && void run("prepare", () => batchLines(token, "prepare", { filters: { ...filters, small: true } }))}
            onApprove={() => token && void run("approve", () => batchLines(token, "approve", { filters: { ...filters, small: true } }))} />

          <p className="muted small tri-count" data-testid="tri-count">{t("tri.count", { n: fmt.num(data.total) })}
            <span className="tri-keys"> · {t("tri.keys")}</span></p>
          {data.lines.length === 0 ? <p className="unavailable">{t("tri.none")}</p> : (
            <div className="table-wrap">
              <table className="wl-table tri-table" data-testid="tri-table">
                <thead>
                  <tr>
                    <SortHead by="claim" label={t("tri.col.line")} />
                    <SortHead by="payer" label={t("tri.col.payerReason")} />
                    <th className="num" aria-sort={ariaSort("amount")}>
                      <button type="button" className="th-sort" onClick={() => sortBy("amount")} data-testid="tri-sort-amount">
                        {t("tri.col.amount")}{sort.by === "amount" && <span aria-hidden="true"> {ariaSort("amount") === "descending" ? "↓" : "↑"}</span>}</button>
                      {!deciding && <> · <button type="button" className="th-sort" onClick={() => sortBy("deadline")} data-testid="tri-sort-deadline">
                        {t("tri.col.deadline")}{sort.by === "deadline" && <span aria-hidden="true"> {ariaSort("deadline") === "descending" ? "↓" : "↑"}</span>}</button></>}
                    </th>
                    <th>{t("tri.col.next")}</th>
                    <th><span className="sr-only">{t("tri.col.action")}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {data.lines.map((l, i) => (
                    <tr key={`${l.claim_ref}|${l.item_seq}`} data-line={`${l.claim_ref}|${l.item_seq}`} data-testid="tri-row"
                      className={[open && sameLine(open.line, l) ? "is-current" : "", i === cursor ? "is-cursor" : ""].join(" ").trim() || undefined}
                      onClick={(e) => { if (!(e.target as HTMLElement).closest("button, a, input, select")) { setCursor(i); setOpen({ line: l, paper: false }); } }}>
                      <td data-label={t("tri.col.line")}>
                        <button type="button" className="link-btn" onClick={() => { setCursor(i); setOpen({ line: l, paper: false }); }}><Ltr>{l.claim_ref} · {l.item_seq}</Ltr></button>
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
                        {!deciding && <span className="muted small tri-expected" data-testid="tri-expected" title={basis(l)}>{t("tri.likely", { amount: fmt.amount(l.expected) })}{l.basis === "prior" && " *"}</span>}
                        <span className="small tri-when">{deciding ? enumLabel(t, "tri.owner", l.owner) : <RowDeadline row={l} />}
                          {view === "escalation" && l.hours_left != null && <span className={`small${l.hours_left < 24 ? " overdue" : " muted"}`}> · {t("tri.hoursLeft", { h: fmt.num(Math.max(0, Math.round(l.hours_left))) })}</span>}</span>
                      </td>
                      <td data-label={t("tri.col.next")}><span className={`tri-next tri-${l.bucket}${l.query?.overdue ? " is-overdue" : ""}`} dir="auto">{nextStep(l)}</span></td>
                      <td className="nowrap"><RowAction line={l} canEdit={canEdit} canApprove={decides(l.queue)} busy={busy != null}
                        onOpen={(paper) => { setCursor(i); setOpen({ line: l, paper }); }} onPackage={() => { setPkgQueue(l.queue); setPkg(packageRow(l)); }}
                        onReopen={() => token && void run("reopen", () => decideLines(token, "reopen", { lines: [{ claim_ref: l.claim_ref, item_seq: l.item_seq }] }))} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!deciding && data.lines.some((l) => l.basis === "prior") && <p className="muted small">{t("tri.basisNote")}</p>}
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

          {data.synthetic && (
            <BenchPanel onCases={setCases} onShow={(ref) => { setView("ready"); setPayer(""); setQuery(ref); setPage(1); }} />
          )}
        </section>
      )}

      {panel && data && (
        <DrawerShell onClose={() => setPanel(null)} labelledBy="tri-panel-h" testId={`tri-panel-${panel}`} closeLabel={t("drawer.close")}
          head={<h3 id="tri-panel-h" className="drawer-title">{t(`tri.panel.${panel}` as MsgKey)}</h3>}>
          <div className="drawer-body tri-panel">
            {panel === "requests" && (
              <>
                <p className="muted small">{t("tri.panel.requestsLede")}</p>
                <NeedsStrip canEdit={canEdit} revision={data.summary} onChanged={load} />
                <CoverageStrip canEdit={canEdit} onChanged={load} />
                {canEdit && decides("physician") && <RoundSheet onDone={load} />}
                {requests === 0 && <p className="muted">{t("tri.panel.nothing")}</p>}
              </>
            )}
            {panel === "drop" && <BulkDrop onDone={load} />}
            {panel === "file" && intake}
          </div>
        </DrawerShell>
      )}
      {open && !pkg && (
        <TriageDrawer line={open.line} focusPaper={open.paper} canEdit={canEdit} onRead={onRead} onClose={() => setOpen(null)}
          output={data?.settings?.output ?? "portal"}
          onChanged={load} decides={decides(open.line.queue)}
          sample={cases.find((c) => c.claim_ref === open.line.claim_ref && c.item_seq === open.line.item_seq)}
          onOpenPackage={(l) => { setPkgQueue(l.queue); setPkg(packageRow(l)); }} />
      )}
      {pkg && <PackageDrawer row={pkg} canEdit={canEdit} canApprove={decides(pkgQueue)} onChanged={load} onClose={() => setPkg(null)} />}
    </section>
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
  return (
    <div className="tri-mine" data-testid="tri-mine">
      {mine && mine.length > 0 && (
        <label className="check"><input type="checkbox" checked={on} onChange={(e) => onToggle(e.target.checked)} data-testid="tri-mine-on" />
          {t(kind === "departments" ? "tri.mineDept.only" : "tri.mine.only", { n: mine.length })}</label>
      )}
      <Disclosure title={t(kind === "departments" ? (mine?.length ? "tri.mineDept.edit" : "tri.mineDept.set") : mine?.length ? "tri.mine.edit" : "tri.mine.set")}
        icon={kind === "departments" ? "building" : "payer"} testId={kind === "departments" ? "tri-mine-dept" : "tri-mine-edit"}>
        <div className="chip-row">
          {payers.map((p) => (
            <label key={p} className="check"><input type="checkbox" checked={picked.includes(p)}
              onChange={(e) => setPicked((x) => (e.target.checked ? [...x, p] : x.filter((y) => y !== p)))} /><span dir="auto">{p}</span></label>
          ))}
        </div>
        <button type="button" className="btn btn-sm" onClick={() => onSave(picked)} data-testid="tri-mine-save">{t("tri.mine.save")}</button>
      </Disclosure>
    </div>
  );
}

/** One action for many lines, where a view has one: approve the write-off basket, send lines to patient accounts, or
 * prepare and approve the small lines' packages. */
function BatchBar({ view, queue, cell, small, canEdit, canApprove, busy, onWriteOff, onPatient, onPrepare, onApprove }: {
  view: View; queue: Queue; cell: { items: number; at_stake: number }; small: number; canEdit: boolean; canApprove: boolean;
  busy: string | null; onWriteOff: () => void; onPatient: () => void; onPrepare: () => void; onApprove: () => void;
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
  if (view === "ready" && queue === "specialist" && canEdit) {
    return (
      <div className="batch-bar" data-testid="tri-batch">
        <p>{t("tri.batch.smallLede", { limit: fmt.num(small) })}</p>
        <button type="button" className="btn" disabled={busy != null} onClick={onPrepare} data-testid="tri-batch-prepare">{t("tri.batch.prepare")}</button>
        {canApprove && <button type="button" className="btn btn-primary" disabled={busy != null} onClick={onApprove} data-testid="tri-batch-approve">{t("tri.batch.approve")}</button>}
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
