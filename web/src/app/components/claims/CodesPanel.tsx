import { useCallback, useEffect, useState } from "react";
import { MAPPING_STATUSES, decideMapping, listMappings, searchSbs, suggestFromClaims, type CodeMapping, type MappingPage, type SbsCandidate } from "../../../shared/api/codes";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";

const PAGE_SIZE = 25;

/** One internal service: the proposed SBS code(s), the other candidates, a search, and the decision. */
function Review({ item, canEdit, onDone }: { item: CodeMapping; canEdit: boolean; onDone: () => void }) {
  const { token } = useAuth();
  const t = useT();
  const [picked, setPicked] = useState<string[]>(item.standard_codes);
  const [extra, setExtra] = useState<SbsCandidate[]>([]);
  const [q, setQ] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const shown = [...item.candidates, ...extra.filter((e) => !item.candidates.some((c) => c.code === e.code))];
  const toggle = (code: string) => setPicked((p) => (p.includes(code) ? p.filter((c) => c !== code) : [...p, code]));

  async function decide(status: "confirmed" | "rejected") {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await decideMapping(token, item.internal_code, status, status === "confirmed" ? picked : []);
      onDone();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mapping-review" data-testid="mapping-review">
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      <ul className="plain candidates">
        {shown.map((c) => (
          <li key={c.code}>
            <label className="check-inline">
              <input type="checkbox" checked={picked.includes(c.code)} disabled={!canEdit} onChange={() => toggle(c.code)} />
              <Ltr><code>{c.code}</code></Ltr><span className="cell-sub" dir="ltr">{c.description || t("codes.noDescription")}</span>
              <span className="muted small"> · {c.block_title}</span>
            </label>
          </li>
        ))}
      </ul>
      <form className="filter-row" onSubmit={(e) => { e.preventDefault(); if (token && q.trim()) searchSbs(token, q.trim(), item.category ?? undefined).then((r) => setExtra(r.candidates)).catch(setError); }}>
        <label className="field grow"><span>{t("codes.search")}</span><input value={q} onChange={(e) => setQ(e.target.value)} dir="ltr" /></label>
        <button type="submit" className="btn">{t("codes.find")}</button>
      </form>
      <div className="row-actions">
        <button type="button" className="btn btn-primary" disabled={!canEdit || busy || picked.length === 0} onClick={() => void decide("confirmed")}>{t("codes.confirm")}</button>
        <button type="button" className="btn" disabled={!canEdit || busy} onClick={() => void decide("rejected")}>{t("codes.reject")}</button>
      </div>
    </div>
  );
}

/** The review queue of internal service codes and their SBS V3 codes, biggest volume first. */
export function CodesPanel({ canEdit }: { canEdit: boolean }) {
  const { token } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const [data, setData] = useState<MappingPage | null>(null);
  const [status, setStatus] = useState("suggested");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!token) return;
    listMappings(token, { status: status || undefined, q: q.trim() || undefined, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE })
      .then((d) => { setData(d); setError(null); })
      .catch(setError);
  }, [token, status, q, page]);
  useEffect(load, [load]);

  async function suggest() {
    if (!token) return;
    setNote(null);
    try {
      const r = await suggestFromClaims(token);
      setNote(t("codes.suggested", { suggested: fmt.num(r.suggested), kept: fmt.num(r.kept), unmatched: fmt.num(r.unmatched), drugs: fmt.num(r.drugs) }));
      load();
    } catch (e) {
      setError(e);
    }
  }

  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  return (
    <section aria-labelledby="codes-h">
      <h2 id="codes-h">{t("codes.title")}</h2>
      <p className="lede">{t("codes.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {data && (
        <ul className="kpis" data-testid="codes-kpis">
          {MAPPING_STATUSES.map((s) => (
            <li key={s} className="kpi"><span className="kpi-label">{enumLabel(t, "mapping", s)}</span><span className="kpi-value"><Ltr>{fmt.num(data.by_status[s] ?? 0)}</Ltr></span></li>
          ))}
        </ul>
      )}
      <div className="filter-row">
        <label className="field">
          <span>{t("codes.status")}</span>
          <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="">{t("agent.filter.all")}</option>
            {MAPPING_STATUSES.map((s) => <option key={s} value={s}>{enumLabel(t, "mapping", s)}</option>)}
          </select>
        </label>
        <label className="field grow"><span>{t("rec.filter.search")}</span><input type="search" value={q} dir="auto" onChange={(e) => { setQ(e.target.value); setPage(1); }} /></label>
        <button type="button" className="btn" disabled={!canEdit} onClick={() => void suggest()} data-testid="codes-suggest">{t("codes.suggest")}</button>
      </div>
      {note && <p className="ok-note" role="status">{note}</p>}
      {data === null && error == null && <Spinner label={t("common.loading")} />}
      {data && data.mappings.length === 0 && <p className="unavailable">{t("codes.none")}</p>}
      {data && data.mappings.length > 0 && (
        <div className="table-wrap">
          <table data-testid="codes-table">
            <thead><tr><th>{t("codes.col.internal")}</th><th className="num">{t("codes.col.lines")}</th><th>{t("codes.col.sbs")}</th><th>{t("codes.col.status")}</th><th><span className="sr-only">{t("agent.open")}</span></th></tr></thead>
            <tbody>
              {data.mappings.map((m) => {
                const top = m.candidates.find((c) => m.standard_codes.includes(c.code));
                return [
                  <tr key={m.internal_code} data-testid="codes-row">
                    <td><Ltr><code>{m.internal_code}</code></Ltr> <span dir="auto">{m.internal_name}</span></td>
                    <td className="num"><Ltr>{fmt.num(m.lines)}</Ltr></td>
                    <td>{m.standard_codes.length ? <><Ltr><code>{m.standard_codes.join(", ")}</code></Ltr>{top && <span className="cell-sub muted small" dir="ltr">{top.description}</span>}</> : "-"}
                      {m.confidence && m.status === "suggested" && <span className="muted small"> · {enumLabel(t, "confidence", m.confidence)}</span>}</td>
                    <td><span className={`status-chip map-${m.status}`}>{enumLabel(t, "mapping", m.status)}</span></td>
                    <td><button type="button" className="btn" aria-expanded={open === m.internal_code} onClick={() => setOpen(open === m.internal_code ? null : m.internal_code)}>{t("codes.review")}</button></td>
                  </tr>,
                  open === m.internal_code && (
                    <tr key={`${m.internal_code}-review`}><td colSpan={5}><Review item={m} canEdit={canEdit} onDone={() => { setOpen(null); load(); }} /></td></tr>
                  ),
                ];
              })}
            </tbody>
          </table>
        </div>
      )}
      {pages > 1 && (
        <nav className="pager" aria-label={t("rec.pager")}>
          <button type="button" className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t("rec.prev")}</button>
          <span className="muted"><Ltr>{page} / {pages}</Ltr></span>
          <button type="button" className="btn" disabled={page >= pages} onClick={() => setPage(page + 1)}>{t("rec.next")}</button>
        </nav>
      )}
    </section>
  );
}
