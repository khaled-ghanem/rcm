import { useCallback, useEffect, useState } from "react";
import {
  downloadTriage, getTriage,
  type BenchCase, type Bucket, type DrawerRow, type PaperReading, type TriageLine, type TriagePage,
} from "../../../shared/api/claims";
import { errorMessage, saveBlob } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { IntakeCard } from "../Intake";
import { BenchPanel } from "./BenchPanel";
import { ClaimsFileDrop } from "./ClaimsFileDrop";
import { RowDeadline } from "./Deadline";
import { PackageDrawer } from "./PackageDrawer";
import { TriageDrawer } from "./TriageDrawer";

const PAGE_SIZE = 25;
/** The worklist's tabs: everything, then the three a specialist works through (and "a person decides" when any). */
const TABS: (Bucket | "")[] = ["", "ready", "document", "close", "review"];

const sameLine = (a: TriageLine, b: TriageLine) => a.claim_ref === b.claim_ref && a.item_seq === b.item_seq;

/** The claim's package as the package drawer needs it, from one of its lines. */
const packageRow = (l: TriageLine): DrawerRow => ({
  claim_ref: l.claim_ref, payer: l.payer, payer_ar: l.payer_ar, denied_items: l.claim_lines, at_stake: l.claim_at_stake,
  deadline: l.deadline, payer_due: l.payer_due, package: l.package ? { id: l.package.id } : null,
});

/**
 * Denial Recovery's workspace (docs/recovery_two_stage.md), in two steps. 1: the denied claims file (the payers'
 * ClaimResponse messages, or claims with their answers as Excel / CSV); no clinical paper is asked for here. 2: every
 * denied line sorted into a tab with its next step: ready lines go straight to their letter or correction, a line
 * that needs a paper names the one paper and takes it in its drawer, and the agent reads it there (stage 2).
 */
export function TriagePanel({ canEdit, canApprove = canEdit }: { canEdit: boolean; canApprove?: boolean }) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const nameIn = useNameIn();
  const fmt = useFmt();
  const [data, setData] = useState<TriagePage | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [bucket, setBucket] = useState<Bucket | "">("");
  const [payer, setPayer] = useState("");
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<{ line: TriageLine; paper: boolean } | null>(null);
  const [pkg, setPkg] = useState<DrawerRow | null>(null);
  const [exporting, setExporting] = useState(false);
  const [cases, setCases] = useState<BenchCase[]>([]); // the demo's test cases, for their sample papers

  useEffect(() => {
    const id = window.setTimeout(() => { setQ(query.trim()); setPage(1); }, 300);
    return () => window.clearTimeout(id);
  }, [query]);

  const load = useCallback(() => {
    if (!token) return;
    getTriage(token, { bucket: bucket || undefined, payer: payer || undefined, q: q || undefined, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE })
      .then((r) => {
        setData(r);
        setOpen((o) => (o ? { ...o, line: r.lines.find((x) => sameLine(x, o.line)) ?? o.line } : o));
        setError(null);
      })
      .catch((e) => setError(e));
  }, [token, bucket, payer, q, page]);
  useEffect(load, [load]);

  function onRead(line: TriageLine, reading: PaperReading) {
    const update = (x: TriageLine) => (sameLine(x, line) ? { ...x, resolution: reading } : x);
    setData((d) => (d ? { ...d, lines: d.lines.map(update) } : d));
    setOpen((o) => (o ? { ...o, line: update(o.line) } : o));
    if (reading.stored) load(); // kept: the line may have moved to "ready"
  }

  async function exportBook() {
    if (!token) return;
    setExporting(true);
    try {
      const { blob, filename } = await downloadTriage(token, lang, { bucket: bucket || undefined, payer: payer || undefined, q: q || undefined });
      saveBlob(blob, filename);
    } catch (e) {
      setError(e);
    } finally {
      setExporting(false);
    }
  }

  /** The demo: open a line that needs a paper at once, to try stage 2 with the sample papers. */
  async function trySample() {
    if (!token) return;
    try {
      const r = await getTriage(token, { bucket: "document", limit: 1 });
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
  const nextStep = (l: TriageLine) => {
    if (l.resolution) return t(l.resolution.sufficient ? "tri.result.enough" : "tri.result.notEnough");
    if (l.bucket === "document" && l.request) return lang === "ar" ? l.request.label_ar : l.request.label_en;
    if (l.bucket === "review") return t("tri.bucket.review");
    return enumLabel(t, "tri.pathway", l.pathway);
  };
  const tabCount = (b: Bucket | "") => (b ? summary?.buckets[b].items ?? 0 : summary?.items ?? 0);
  const pick = (b: Bucket | "") => { setBucket(b); setPage(1); };
  const loaded = { lines: fmt.num(summary?.items ?? 0), claims: fmt.num(summary?.claims ?? 0) };

  return (
    <section aria-labelledby="tri-h" data-testid="triage">
      <h2 id="tri-h" className="sr-only">{t("svc.recovery.view.triage")}</h2>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />

      {summary && (
        <IntakeCard step="1" title={t("intake.rec.title")} lede={t("intake.rec.lede")} hasData={hasData} template="claims"
          testId="tri-intake" summary={t(data?.synthetic ? "intake.rec.demoLoaded" : "intake.rec.loaded", loaded)}>
          {data?.synthetic ? (
            <div className="intake-demo" data-testid="tri-synthetic">
              <p><Icon name="info" size={16} /> {t("intake.rec.demo")}</p>
              {hasData && (
                <button type="button" className="btn btn-primary" onClick={() => void trySample()} data-testid="tri-try-sample">
                  <Icon name="play" size={16} />{t("intake.rec.trySample")}
                </button>
              )}
            </div>
          ) : !canEdit ? <p className="muted">{t("up.viewer")}</p> : (
            <>
              <ClaimsFileDrop table="claims" fhir replaceable={hasData} title={t("intake.rec.drop")} hint={t("intake.rec.formats")}
                onLoaded={() => { pick(""); load(); }} />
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
                </div>
              </Disclosure>
            </>
          )}
        </IntakeCard>
      )}

      {summary && data && hasData && (
        <section className="tri-work" aria-labelledby="tri-work-h">
          <div className="tri-work-head">
            <span className="intake-step" aria-hidden="true">2</span>
            <div>
              <h2 id="tri-work-h">{t("intake.rec.step2")}</h2>
              <p className="muted small">{t("tri.lede")}</p>
            </div>
          </div>

          <dl className="kpi-strip" data-testid="tri-kpis">
            <div className="kpi-cell">
              <dt>{t("tri.kpi.denied")}</dt>
              <dd><Ltr>{fmt.amount(summary.at_stake)}</Ltr> <small>{t("kpi.sar")}</small></dd>
              <dd className="kpi-note">{t("tri.bucketCount", loaded)}</dd>
            </div>
            <div className="kpi-cell">
              <dt>{t("tri.kpi.recoverable")}</dt>
              <dd><Ltr>{fmt.amount(Math.max(0, summary.at_stake - summary.buckets.close.at_stake))}</Ltr> <small>{t("kpi.sar")}</small></dd>
              <dd className="kpi-note">{t("tri.kpi.recoverableNote")}</dd>
            </div>
            <div className="kpi-cell is-green">
              <dt>{t("tri.kpi.ready")}</dt>
              <dd><Ltr>{fmt.num(summary.buckets.ready.items)}</Ltr> <small>{t("tri.kpi.lines")}</small></dd>
              <dd className="kpi-note"><Ltr>{fmt.amount(summary.buckets.ready.at_stake)}</Ltr> {t("kpi.sar")}</dd>
            </div>
            <div className="kpi-cell is-amber">
              <dt>{t("tri.kpi.document")}</dt>
              <dd><Ltr>{fmt.num(summary.buckets.document.items)}</Ltr> <small>{t("tri.kpi.lines")}</small></dd>
              <dd className="kpi-note"><Ltr>{fmt.amount(summary.buckets.document.at_stake)}</Ltr> {t("kpi.sar")}</dd>
            </div>
          </dl>

          <div className="wl-tabs" role="tablist" aria-label={t("svc.recovery.view.triage")} data-testid="tri-tabs">
            {TABS.filter((b) => b !== "review" || tabCount("review") > 0 || bucket === "review").map((b) => (
              <button key={b || "all"} type="button" role="tab" aria-selected={bucket === b} className={`wl-tab${b ? ` is-${b}` : ""}`}
                onClick={() => pick(b)} data-testid={`tri-tab-${b || "all"}`}>
                {b ? enumLabel(t, "tri.bucket", b) : t("tri.tab.all")}
                <span className="wl-count"><Ltr>{fmt.num(tabCount(b))}</Ltr></span>
              </button>
            ))}
          </div>
          {bucket && <p className="muted small wl-hint">{enumLabel(t, "tri.bucketHint", bucket)}</p>}

          <div className="filter-row" data-testid="tri-filters">
            <label className="field">
              <span>{t("tri.filter.payer")}</span>
              <select value={payer} onChange={(e) => { setPayer(e.target.value); setPage(1); }}>
                <option value="">{t("tri.filter.all")}</option>
                {data.payers.map((p) => <option key={p} value={p} dir="auto">{p}</option>)}
              </select>
            </label>
            <label className="field grow">
              <span>{t("tri.filter.search")}</span>
              <input type="search" value={query} placeholder={t("tri.filter.searchHint")} dir="auto" onChange={(e) => setQuery(e.target.value)} />
            </label>
            <button type="button" className="btn" disabled={exporting || data.total === 0} onClick={() => void exportBook()} data-testid="tri-export">
              <Icon name="download" size={16} />{t("tri.export")}
            </button>
          </div>
          <p className="muted small" data-testid="tri-count">{t("tri.count", { n: fmt.num(data.total) })}</p>
          {data.lines.length === 0 ? <p className="unavailable">{t("tri.none")}</p> : (
            <div className="table-wrap">
              <table className="wl-table" data-testid="tri-table">
                <thead>
                  <tr>
                    <th>{t("tri.col.line")}</th><th>{t("tri.col.service")}</th><th>{t("tri.col.payer")}</th><th>{t("tri.col.reason")}</th>
                    <th className="num">{t("tri.col.amount")}</th><th>{t("tri.col.deadline")}</th><th>{t("tri.col.next")}</th>
                    <th><span className="sr-only">{t("tri.col.action")}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {data.lines.map((l) => (
                    <tr key={`${l.claim_ref}|${l.item_seq}`} data-line={`${l.claim_ref}|${l.item_seq}`} data-testid="tri-row"
                      className={open && sameLine(open.line, l) ? "is-current" : undefined}>
                      <td className="nowrap"><button type="button" className="link-btn" onClick={() => setOpen({ line: l, paper: false })}><Ltr>{l.claim_ref} · {l.item_seq}</Ltr></button></td>
                      <td dir="auto">{l.service_name || l.service_code}</td>
                      <td dir="auto">{nameIn(l.payer, l.payer_ar)}</td>
                      <td className="nowrap">{l.code ? <Ltr>{l.code}</Ltr> : <span className="muted">{t("tri.noCode")}</span>}</td>
                      <td className="num"><Ltr>{fmt.amount(l.at_stake)}</Ltr></td>
                      <td><RowDeadline row={l} /></td>
                      <td><span className={`tri-next tri-${l.bucket}`} dir="auto">{nextStep(l)}</span></td>
                      <td className="nowrap"><RowAction line={l} canEdit={canEdit}
                        onOpen={(paper) => setOpen({ line: l, paper })} onPackage={() => setPkg(packageRow(l))} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {pages > 1 && (
            <nav className="pager" aria-label={t("rec.pager")}>
              <button type="button" className="btn" disabled={current <= 1} onClick={() => setPage(current - 1)}>{t("rec.prev")}</button>
              <span className="muted"><Ltr>{current} / {pages}</Ltr></span>
              <button type="button" className="btn" disabled={current >= pages} onClick={() => setPage(current + 1)}>{t("rec.next")}</button>
            </nav>
          )}

          {bucket === "close" && owners.length > 0 && (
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
            <BenchPanel onCases={setCases} onShow={(ref) => { setBucket(""); setPayer(""); setQuery(ref); setPage(1); }} />
          )}
        </section>
      )}

      {open && !pkg && (
        <TriageDrawer line={open.line} focusPaper={open.paper} canEdit={canEdit} onRead={onRead} onClose={() => setOpen(null)}
          sample={cases.find((c) => c.claim_ref === open.line.claim_ref && c.item_seq === open.line.item_seq)}
          onOpenPackage={(l) => setPkg(packageRow(l))} />
      )}
      {pkg && <PackageDrawer row={pkg} canEdit={canEdit} canApprove={canApprove} onChanged={load} onClose={() => setPkg(null)} />}
    </section>
  );
}

/** The one action a row offers, by what the line needs: its letter or correction, its paper, or a look. */
function RowAction({ line, canEdit, onOpen, onPackage }: {
  line: TriageLine; canEdit: boolean; onOpen: (paper: boolean) => void; onPackage: () => void;
}) {
  const t = useT();
  const label = t("tri.openLine", { claim: line.claim_ref, seq: line.item_seq });
  if (line.bucket === "ready" && canEdit) {
    return (
      <button type="button" className="btn btn-sm btn-primary" onClick={onPackage} aria-label={`${t("tri.act.ready")}: ${label}`} data-testid="tri-act">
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
