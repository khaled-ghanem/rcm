import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  BUCKETS, downloadTriage, getTriage,
  type BenchCase, type Bucket, type DrawerRow, type PaperReading, type TriageLine, type TriagePage,
} from "../../../shared/api/claims";
import { errorMessage, saveBlob } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { BenchPanel } from "./BenchPanel";
import { RowDeadline } from "./Deadline";
import { PackageDrawer } from "./PackageDrawer";
import { TriageDrawer } from "./TriageDrawer";

const PAGE_SIZE = 25;
const TONE: Record<Bucket, string> = { ready: "kpi-green", document: "kpi-yellow", close: "kpi-grey", review: "kpi-accent" };

const sameLine = (a: TriageLine, b: TriageLine) => a.claim_ref === b.claim_ref && a.item_seq === b.item_seq;

/** The claim's package as the package drawer needs it, from one of its lines. */
const packageRow = (l: TriageLine): DrawerRow => ({
  claim_ref: l.claim_ref, payer: l.payer, payer_ar: l.payer_ar, denied_items: l.claim_lines, at_stake: l.claim_at_stake,
  deadline: l.deadline, payer_due: l.payer_due, package: l.package ? { id: l.package.id } : null,
});

/** Stage 1 of the two-stage intake (docs/recovery_two_stage.md): every denied line in one of four buckets, each with
 * its next step; a line that needs a paper is opened, the paper uploaded and read there. */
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
  const [open, setOpen] = useState<TriageLine | null>(null);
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
        setOpen((o) => (o ? r.lines.find((x) => sameLine(x, o)) ?? o : o));
        setError(null);
      })
      .catch((e) => setError(e));
  }, [token, bucket, payer, q, page]);
  useEffect(load, [load]);

  function onRead(line: TriageLine, reading: PaperReading) {
    const update = (x: TriageLine) => (sameLine(x, line) ? { ...x, resolution: reading } : x);
    setData((d) => (d ? { ...d, lines: d.lines.map(update) } : d));
    setOpen((o) => (o ? update(o) : o));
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

  if (data === null && error == null) return <Spinner label={t("common.loading")} />;
  const summary = data?.summary;
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));
  const current = Math.min(page, pages);
  const owners = Object.entries(summary?.close_owners ?? {});
  const nextStep = (l: TriageLine) => {
    if (l.resolution) return t(l.resolution.sufficient ? "tri.result.enough" : "tri.result.notEnough");
    if (l.bucket === "document" && l.request) return lang === "ar" ? l.request.label_ar : l.request.label_en;
    if (l.bucket === "review") return t("tri.bucket.review");
    return enumLabel(t, "tri.pathway", l.pathway);
  };

  return (
    <section aria-labelledby="tri-h" data-testid="triage">
      <h2 id="tri-h" className="sr-only">{t("svc.recovery.view.triage")}</h2>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {summary && summary.items === 0 && !bucket && !payer && !q ? (
        <section className="onboard is-dark" data-testid="tri-empty" aria-labelledby="tri-empty-h">
          <div>
            <h3 id="tri-empty-h">{t("tri.empty.title")}</h3>
            <p>{t("tri.empty.body")}</p>
            <div className="onboard-actions">
              {canEdit && <Link to="/upload?type=claims" className="btn btn-gold btn-lg"><Icon name="upload" size={18} />{t("svc.recovery.action")}</Link>}
              <Link to="/recovery/cases" className="btn btn-lg hero-secondary">{t("rec.onboard.cases")}</Link>
            </div>
          </div>
        </section>
      ) : summary && data && (
        <>
          <p className="lede">{t("tri.lede")}</p>
          {data.synthetic && <p className="banner banner-info" data-testid="tri-synthetic"><Icon name="info" size={16} /> {t("tri.synthetic")}</p>}
          <div className="tri-buckets" role="group" aria-label={t("svc.recovery.view.triage")} data-testid="tri-buckets">
            {BUCKETS.map((b) => {
              const s = summary.buckets[b];
              const on = bucket === b;
              return (
                <button key={b} type="button" className={`tri-bucket ${TONE[b]}${on ? " on" : ""}`} aria-pressed={on}
                  onClick={() => { setBucket(on ? "" : b); setPage(1); }} data-testid={`tri-bucket-${b}`}>
                  <span className="kpi-label">{enumLabel(t, "tri.bucket", b)}</span>
                  <span className="kpi-value"><Ltr>{fmt.amount(s.at_stake)}</Ltr> <small>{t("kpi.sar")}</small></span>
                  <span className="kpi-sub">{t("tri.bucketCount", { lines: fmt.num(s.items), claims: fmt.num(s.claims) })}</span>
                  <span className="tri-hint">{enumLabel(t, "tri.bucketHint", b)}</span>
                </button>
              );
            })}
          </div>

          {owners.length > 0 && (
            <Disclosure title={t("tri.owners.title")} icon="users" testId="tri-owners">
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
              <table data-testid="tri-table">
                <thead>
                  <tr>
                    <th>{t("tri.col.line")}</th><th>{t("tri.col.service")}</th><th>{t("tri.col.payer")}</th><th>{t("tri.col.reason")}</th>
                    <th className="num">{t("tri.col.amount")}</th><th>{t("tri.col.deadline")}</th><th>{t("tri.col.next")}</th>
                    <th><span className="sr-only">{t("tri.open")}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {data.lines.map((l) => (
                    <tr key={`${l.claim_ref}|${l.item_seq}`} data-line={`${l.claim_ref}|${l.item_seq}`} data-testid="tri-row">
                      <td className="nowrap"><button type="button" className="link-btn" onClick={() => setOpen(l)}><Ltr>{l.claim_ref} · {l.item_seq}</Ltr></button></td>
                      <td dir="auto">{l.service_name || l.service_code}</td>
                      <td dir="auto">{nameIn(l.payer, l.payer_ar)}</td>
                      <td className="nowrap">{l.code ? <Ltr>{l.code}</Ltr> : <span className="muted">{t("tri.noCode")}</span>}</td>
                      <td className="num"><Ltr>{fmt.amount(l.at_stake)}</Ltr></td>
                      <td><RowDeadline row={l} /></td>
                      <td><span className={`tri-next tri-${l.bucket}`} dir="auto">{nextStep(l)}</span></td>
                      <td>
                        <button type="button" className="btn" onClick={() => setOpen(l)}
                          aria-label={t("tri.openLine", { claim: l.claim_ref, seq: l.item_seq })}>{t("tri.open")}</button>
                      </td>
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
        </>
      )}
      {open && !pkg && (
        <TriageDrawer line={open} canEdit={canEdit} onRead={onRead} onClose={() => setOpen(null)}
          sample={cases.find((c) => c.claim_ref === open.claim_ref && c.item_seq === open.item_seq)}
          onOpenPackage={(l) => setPkg(packageRow(l))} />
      )}
      {pkg && <PackageDrawer row={pkg} canEdit={canEdit} canApprove={canApprove} onChanged={load} onClose={() => setPkg(null)} />}
    </section>
  );
}
