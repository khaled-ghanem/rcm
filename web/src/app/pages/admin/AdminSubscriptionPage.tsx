import { useCallback, useEffect, useState } from "react";
import { chooseSites, getMySubscription, setFourEyes, setRecoverySettings, type MyService, type MySubscription } from "../../../shared/api/plan";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { ServiceGlyph } from "../../../shared/components/ServiceGlyph";
import { useT, useTitle, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { useAuth } from "../../auth";
import { useFailure } from "../../components/admin/AdminPanels";
import { Phase } from "./OwnerTenantsPage";

/** The branches one service covers: all of them, or a number the admin picks from (within what was bought). */
function Branches({ s, sites, canEdit, onSaved }: {
  s: MyService; sites: MySubscription["sites"]; canEdit: boolean; onSaved: (next: MySubscription) => void;
}) {
  const t = useT();
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [picked, setPicked] = useState<number[]>(s.covered ?? []);
  const [busy, setBusy] = useState(false);
  useEffect(() => setPicked(s.covered ?? []), [s.covered]);
  if (s.sites_limit == null) return <p className="small"><Icon name="building" size={14} /> {t("plan.allBranches")}</p>;
  const open = sites.filter((x) => x.active);
  const changed = JSON.stringify([...picked].sort()) !== JSON.stringify([...(s.covered ?? [])].sort());
  const over = picked.length > s.sites_limit;
  async function save() {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await chooseSites(token, s.service, picked));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="plan-branches">
      <p className="small"><Icon name="building" size={14} /> {t("plan.branchesOf", { n: picked.length, limit: s.sites_limit })}</p>
      <ErrorBanner message={message} />
      {open.length === 0 ? <p className="muted small">{t("plan.noBranches")}</p> : (
        <div className="svc-picker-list">
          {open.map((x) => (
            <label key={x.id} className="svc-picker-item">
              <input type="checkbox" checked={picked.includes(x.id)} disabled={!canEdit || busy}
                onChange={(e) => setPicked(e.target.checked ? [...picked, x.id] : picked.filter((p) => p !== x.id))} />
              <span><bdi>{x.name}</bdi></span>
            </label>
          ))}
        </div>
      )}
      {over && <p className="terms-bad">{t("plan.overLimit", { limit: s.sites_limit })}</p>}
      {canEdit && changed && (
        <span className="row-actions">
          <button type="button" className="btn btn-sm btn-primary" disabled={busy || over} onClick={() => void save()}>{t("users.save")}</button>
          <button type="button" className="btn btn-sm btn-quiet" onClick={() => setPicked(s.covered ?? [])}>{t("users.cancel")}</button>
        </span>
      )}
    </div>
  );
}

/**
 * What the organization bought (docs/ARCHITECTURE.md, "Access model"): each service's state and dates, its people and seats, the
 * contract price, and the branches it covers (the admin chooses them within the number bought). The four-eyes rule
 * of Denial Recovery is set here too.
 */
export function AdminSubscriptionPage() {
  const t = useT();
  const fmt = useFmt();
  const { token, me } = useAuth();
  useTitle(t("plan.title"));
  const { setError, message } = useFailure();
  const [data, setData] = useState<MySubscription | null>(null);
  const admin = me?.role === "admin" && !me?.support;
  const load = useCallback(() => { if (token) getMySubscription(token).then(setData).catch(setError); }, [token, setError]);
  useEffect(load, [load]);
  async function recovery(body: Parameters<typeof setRecoverySettings>[1]) {
    if (!token) return;
    try {
      await setRecoverySettings(token, body);
      load();
    } catch (e) {
      setError(e);
    }
  }
  async function fourEyes(on: boolean) {
    if (!token) return;
    try {
      await setFourEyes(token, on);
      load();
    } catch (e) {
      setError(e);
    }
  }
  if (!data) return message ? <ErrorBanner message={message} /> : <Spinner label={t("common.loading")} />;
  return (
    <section aria-labelledby="plan-h" className="adm-page">
      <h1 id="plan-h">{t("plan.title")}</h1>
      <p className="lede">{t("plan.lede")}</p>
      <ErrorBanner message={message} />
      {data.services.length === 0 && <p className="muted">{t("plan.none")}</p>}
      <div className="plan-list">
        {data.services.map((s) => (
          <section key={s.service} className="card adm-card" aria-labelledby={`plan-${s.service}`}>
            <header className="adm-card-head">
              <h2 id={`plan-${s.service}`} className="card-title"><ServiceGlyph id={s.service} />{t(`svc.${s.service}.name` as MsgKey)}</h2>
              <Phase state={s.state} />
            </header>
            <dl className="account-facts">
              {s.ends_on && <div><dt>{t("plan.period")}</dt><dd>{fmt.date(s.starts_on ?? "")} → {fmt.date(s.ends_on)}</dd></div>}
              <div><dt>{t("plan.people")}</dt><dd>{s.seats != null ? t("users.services.seats", { used: s.people, seats: s.seats }) : s.people}</dd></div>
              {s.monthly_price != null && (
                <div><dt>{t("plan.price")}</dt><dd>{t("plan.perMonth", { amount: fmt.num(s.monthly_price) })}
                  {s.billing && <span className="muted small"> · {t(`plan.billing.${s.billing}` as MsgKey)}</span>}</dd></div>
              )}
            </dl>
            <Branches s={s} sites={data.sites} canEdit={admin} onSaved={setData} />
            {s.service === "recovery" && (
              <label className="mfa-kept plan-four-eyes">
                <input type="checkbox" checked={data.recovery.four_eyes} disabled={!admin} onChange={(e) => void fourEyes(e.target.checked)} />
                <span>{t("plan.fourEyes")}<small className="muted"> · {t("plan.fourEyesLede")}</small></span>
              </label>
            )}
            {s.service === "recovery" && (
              <div className="filter-row plan-recovery" data-testid="plan-recovery">
                <label className="field narrow">
                  <span>{t("plan.smallSar")}</span>
                  <input type="number" min={0} step={10} defaultValue={data.recovery.small_sar} disabled={!admin}
                    onBlur={(e) => { const v = Number(e.target.value); if (v >= 0 && v !== data.recovery.small_sar) void recovery({ small_sar: v }); }} />
                </label>
                <label className="field">
                  <span>{t("plan.output")}</span>
                  <select value={data.recovery.output} disabled={!admin} onChange={(e) => void recovery({ output: e.target.value as "portal" | "fhir" })}>
                    <option value="portal">{t("plan.output.portal")}</option>
                    <option value="fhir">{t("plan.output.fhir")}</option>
                  </select>
                </label>
                <label className="field narrow">
                  <span>{t("plan.mnFloor")}</span>
                  <input type="number" min={0} step={10} defaultValue={data.recovery.mn_floor} disabled={!admin}
                    onBlur={(e) => { const v = Number(e.target.value); if (v >= 0 && v !== data.recovery.mn_floor) void recovery({ mn_floor: v }); }} />
                </label>
                <label className="field narrow">
                  <span>{t("plan.attachmentMb")}</span>
                  <input type="number" min={0.5} max={50} step={0.5} defaultValue={data.recovery.attachment_mb} disabled={!admin}
                    onBlur={(e) => { const v = Number(e.target.value); if (v >= 0.5 && v <= 50 && v !== data.recovery.attachment_mb) void recovery({ attachment_mb: v }); }} />
                </label>
                <label className="field">
                  <span>{t("plan.reviewer")}</span>
                  <select value={data.recovery.reviewer ?? "shadow"} disabled={!admin} data-testid="plan-reviewer"
                    onChange={(e) => void recovery({ reviewer: e.target.value as "shadow" | "supervised" })}>
                    <option value="shadow">{t("plan.reviewer.shadow")}</option>
                    <option value="supervised">{t("plan.reviewer.supervised")}</option>
                  </select>
                </label>
              </div>
            )}
          </section>
        ))}
      </div>
      <p className="muted small">{t("plan.change")}</p>
    </section>
  );
}
