import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import type { MadeInvitation } from "../../../shared/api/admin";
import { getQuote } from "../../../shared/api/plan";
import { ShowLink } from "../../components/admin/AdminPanels";
import {
  changeTenantModel, codeMessage, createOwnerTenant, errorMessage, getTenantModel, listOwnerTenants, removeOwnerService,
  runReminders, setOwnerService,
  type OrgKind, type OwnerService, type OwnerTenant, type ServiceId, type ServiceTerms, type SubscriptionPhase, type TenantModel,
} from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { ServiceGlyph } from "../../../shared/components/ServiceGlyph";
import { useT, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { PRODUCT_ORDER } from "../../../shared/products";

const PLANS = ["trial", "standard", "enterprise"] as const;
const iso = (d: Date) => d.toISOString().slice(0, 10);
const inDays = (n: number) => iso(new Date(Date.now() + n * 86400000));

export const ORG_KINDS: OrgKind[] = ["hospital", "medical_complex", "clinic", "lab", "radiology", "group", "other"];

export function Phase({ state }: { state: SubscriptionPhase }) {
  const t = useT();
  return <span className={`phase phase-${state}`}>{t(`sub.state.${state}` as MsgKey)}</span>;
}

/**
 * The smart price of this service in the customer's selection (the price book with its branch, bundle and annual
 * discounts; docs/ARCHITECTURE.md, "Access model"), to start the contract price from.
 */
function PriceHint({ service, branches, billing, others, onUse }: {
  service: ServiceId; branches: number; billing: "monthly" | "annual"; others: Partial<Record<ServiceId, number>>;
  onUse: (amount: number) => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const { token } = useAuth();
  const [line, setLine] = useState<{ net: number; list: number; currency: string } | null>(null);
  const [missing, setMissing] = useState(false);
  const key = JSON.stringify([service, branches, billing, others]);
  useEffect(() => {
    if (!token) return;
    let live = true;
    getQuote(token, { ...others, [service]: branches }, billing).then((q) => {
      const mine = q.lines.find((l) => l.service === service);
      if (live && mine) { setLine({ net: Math.round(mine.net_monthly), list: Math.round(mine.list_monthly), currency: q.currency }); setMissing(false); }
    }).catch(() => { if (live) { setLine(null); setMissing(true); } });
    return () => { live = false; };
  }, [token, key]);  // the key holds service, branches, billing and the others
  if (missing) return <p className="muted small terms-price-hint">{t("pricing.noPrice")}</p>;
  if (!line) return null;
  return (
    <p className="small terms-price-hint">
      <Icon name="wallet" size={14} /> {t("pricing.suggested", { amount: fmt.num(line.net), currency: line.currency })}
      {line.list > line.net && <span className="muted"> · {t("pricing.listWas", { amount: fmt.num(line.list) })}</span>}
      <button type="button" className="link-btn" onClick={() => onUse(line.net)}>{t("pricing.use")}</button>
    </p>
  );
}

/** The terms of one service (dates, plan, seats, grace, suspension, branches, the contract price and reference). */
export function TermsForm({ initial, onSave, onCancel, busy, service, others = {} }: {
  initial: ServiceTerms; onSave: (t: ServiceTerms) => void; onCancel: () => void; busy: boolean;
  /** The service and the customer's other services (with their branches): the smart price hint. */
  service?: ServiceId; others?: Partial<Record<ServiceId, number>>;
}) {
  const t = useT();
  const [terms, setTerms] = useState<ServiceTerms>(initial);
  const set = (patch: Partial<ServiceTerms>) => setTerms((x) => ({ ...x, ...patch }));
  const bad = !terms.starts_on || !terms.ends_on || terms.ends_on < terms.starts_on;
  return (
    <form className="terms-form" onSubmit={(e) => { e.preventDefault(); if (!bad) onSave(terms); }}>
      <label className="field"><span>{t("owner.starts")}</span>
        <input type="date" value={terms.starts_on} onChange={(e) => set({ starts_on: e.target.value })} required /></label>
      <label className="field"><span>{t("owner.ends")}</span>
        <input type="date" value={terms.ends_on} onChange={(e) => set({ ends_on: e.target.value })} required /></label>
      <label className="field"><span>{t("owner.plan")}</span>
        <select value={terms.plan ?? "standard"} onChange={(e) => set({ plan: e.target.value as ServiceTerms["plan"] })}>
          {PLANS.map((p) => <option key={p} value={p}>{t(`owner.plan.${p}` as MsgKey)}</option>)}
        </select></label>
      <label className="field"><span>{t("owner.seats")}</span>
        <input type="number" min={1} placeholder={t("owner.seats.none")} value={terms.seats ?? ""}
          onChange={(e) => set({ seats: e.target.value ? Math.max(1, Number(e.target.value)) : null })} /></label>
      <label className="field"><span>{t("owner.grace")}</span>
        <input type="number" min={0} max={90} value={terms.grace_days ?? 14}
          onChange={(e) => set({ grace_days: Math.max(0, Math.min(90, Number(e.target.value) || 0)) })} /></label>
      <label className="field"><span>{t("pricing.branches")}</span>
        <input type="number" min={1} placeholder={t("pricing.branchesAll")} value={terms.sites_limit ?? ""}
          onChange={(e) => set({ sites_limit: e.target.value ? Math.max(1, Number(e.target.value)) : null })} /></label>
      <label className="field"><span>{t("pricing.billing")}</span>
        <select value={terms.billing ?? "monthly"} onChange={(e) => set({ billing: e.target.value as "monthly" | "annual" })}>
          <option value="monthly">{t("plan.billing.monthly")}</option>
          <option value="annual">{t("plan.billing.annual")}</option>
        </select></label>
      <label className="field"><span>{t("pricing.contract")}</span>
        <input type="number" min={0} step="any" placeholder={t("pricing.contractHint")} value={terms.monthly_price ?? ""}
          onChange={(e) => set({ monthly_price: e.target.value === "" ? null : Math.max(0, Number(e.target.value)) })} /></label>
      {service && (
        <PriceHint service={service} branches={terms.sites_limit ?? 1} billing={terms.billing ?? "monthly"} others={others}
          onUse={(amount) => set({ monthly_price: amount })} />
      )}
      <label className="field terms-note"><span>{t("owner.note")}</span>
        <input dir="auto" maxLength={300} placeholder={t("owner.note.hint")} value={terms.note ?? ""} onChange={(e) => set({ note: e.target.value })} /></label>
      <label className="terms-suspend">
        <input type="checkbox" checked={!!terms.suspended} onChange={(e) => set({ suspended: e.target.checked })} />
        {t("owner.suspend")}
      </label>
      {bad && <p className="terms-bad" role="alert">{t("owner.datesBad")}</p>}
      <span className="row-actions">
        <button type="submit" className="btn btn-sm btn-primary" disabled={bad || busy}>{t("users.save")}</button>
        <button type="button" className="btn btn-sm btn-quiet" onClick={onCancel}>{t("users.cancel")}</button>
      </span>
    </form>
  );
}

function ServiceLine({ tenant, s, others, onDone, onError }: {
  tenant: string; s: OwnerService; others: Partial<Record<ServiceId, number>>; onDone: () => void; onError: (e: unknown) => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const { token } = useAuth();
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const save = async (terms: ServiceTerms) => {
    if (!token) return;
    setBusy(true);
    try {
      await setOwnerService(token, tenant, s.service, terms);
      setEditing(false);
      onDone();
    } catch (e) {
      onError(e);
    } finally {
      setBusy(false);
    }
  };
  const left = s.days_left;
  return (
    <li className={`sub-line phase-row-${s.state}`}>
      <div className="sub-line-main">
        <ServiceGlyph id={s.service} />
        <div className="sub-line-text">
          <span className="sub-line-name">{t(`svc.${s.service}.name` as MsgKey)} <Phase state={s.state} />
            {s.plan !== "standard" && <span className="muted small"> · {t(`owner.plan.${s.plan}` as MsgKey)}</span>}</span>
          <span className="muted small">
            {s.ends_on
              ? <>{fmt.date(s.starts_on)} → {fmt.date(s.ends_on)}{left != null && left >= 0 && <> · {t("owner.daysLeft", { n: left })}</>}</>
              : t("owner.noDates")}
            {s.seats != null && <> · {t("owner.seatsN", { n: s.seats })}</>}
            {<> · {s.sites_limit ? t("pricing.branchesN", { n: s.sites_limit }) : t("pricing.branchesAll")}</>}
            {s.monthly_price != null && <> · {t("plan.perMonth", { amount: fmt.num(s.monthly_price) })}</>}
            {s.note && <> · <bdi>{s.note}</bdi></>}
          </span>
        </div>
        {s.ends_on && !editing && (
          <span className="row-actions" style={{ marginTop: 0 }}>
            <button type="button" className="btn btn-sm" onClick={() => setEditing(true)}>{t("owner.edit")}</button>
            <button type="button" className="btn btn-sm btn-quiet" onClick={() => {
              if (token && window.confirm(t("owner.removeConfirm", { service: t(`svc.${s.service}.name` as MsgKey) }))) {
                removeOwnerService(token, tenant, s.service).then(onDone).catch(onError);
              }
            }}>{t("owner.remove")}</button>
          </span>
        )}
      </div>
      {editing && (
        <TermsForm busy={busy} onCancel={() => setEditing(false)} onSave={(x) => void save(x)} service={s.service} others={others}
          initial={{ starts_on: s.starts_on ?? inDays(0), ends_on: s.ends_on ?? inDays(365), plan: s.plan, seats: s.seats,
            grace_days: s.grace_days ?? 14, suspended: s.suspended, note: s.note, sites_limit: s.sites_limit ?? null,
            monthly_price: s.monthly_price ?? null, billing: s.billing ?? "monthly" }} />
      )}
    </li>
  );
}

/** The hospital's prediction model: the general one or its own, a trained candidate and how it compared. */
export function ModelLine({ tenant, onDone, onError }: { tenant: OwnerTenant; onDone: () => void; onError: (e: unknown) => void }) {
  const t = useT();
  const fmt = useFmt();
  const { token } = useAuth();
  const [detail, setDetail] = useState<TenantModel | null>(null);
  const [busy, setBusy] = useState(false);
  const m = tenant.model;
  if (!m) return null;
  const open = () => { if (token) getTenantModel(token, tenant.id).then(setDetail).catch(onError); };
  const act = async (action: "promote" | "rollback") => {
    if (!token) return;
    setBusy(true);
    try {
      setDetail(await changeTenantModel(token, tenant.id, action));
      onDone();
    } catch (e) {
      onError(e);
    } finally {
      setBusy(false);
    }
  };
  const r = detail?.report;
  const pct = (x: number) => fmt.num(Math.round(x * 1000) / 10);
  return (
    <div className="model-line">
      <span className="model-line-main">
        <Icon name="model" size={16} />
        <strong>{t(m.own ? "owner.model.own" : "owner.model.general")}</strong>
        {m.own && m.version && <span className="muted small"><bdi dir="ltr">{m.version}</bdi></span>}
        {m.candidate && <span className={`phase ${m.passed ? "phase-active" : "phase-grace"}`}>{t(m.passed ? "owner.model.ready" : "owner.model.notBetter")}</span>}
        {(m.own || m.candidate) && !detail && <button type="button" className="btn btn-sm btn-quiet" onClick={open}>{t("owner.model.details")}</button>}
      </span>
      {detail && (
        <div className="model-detail">
          {r ? (
            <>
              <p className="small">{t("owner.model.compared", { n: fmt.num(r.held_out_lines) })}</p>
              <table className="model-table">
                <thead><tr><th /><th>{t("owner.model.candidate")}</th><th>{t("owner.model.generalCol")}</th></tr></thead>
                <tbody>
                  <tr><th scope="row">PR-AUC</th><td>{pct(r.candidate_metrics.pr_auc)}%</td><td>{pct(r.general_metrics.pr_auc)}%</td></tr>
                  <tr><th scope="row">{t("owner.model.recall")}</th><td>{pct(r.candidate_metrics.recall_at_p70)}%</td><td>{pct(r.general_metrics.recall_at_p70)}%</td></tr>
                  <tr><th scope="row">{t("owner.model.ece")}</th><td>{pct(r.candidate_metrics.ece)}%</td><td>{pct(r.general_metrics.ece)}%</td></tr>
                </tbody>
              </table>
              {!r.passed && r.reasons.length > 0 && <ul className="model-why">{r.reasons.map((x) => <li key={x} dir="ltr">{x}</li>)}</ul>}
            </>
          ) : <p className="muted small">{t("owner.model.noReport")}</p>}
          <span className="row-actions">
            {m.candidate && r?.passed && <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => void act("promote")}>{t("owner.model.promote")}</button>}
            {m.own && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void act("rollback")}>{t("owner.model.rollback")}</button>}
            <button type="button" className="btn btn-sm btn-quiet" onClick={() => setDetail(null)}>{t("owner.model.hide")}</button>
          </span>
        </div>
      )}
    </div>
  );
}

/** A hospital's services: each one's terms (edit, remove) and adding a service it does not have. */
export function SubscriptionPanel({ tenant, onDone, onError }: { tenant: OwnerTenant; onDone: () => void; onError: (e: unknown) => void }) {
  const t = useT();
  const { token } = useAuth();
  const [adding, setAdding] = useState<ServiceId | null>(null);
  const [busy, setBusy] = useState(false);
  const dated = tenant.legacy ? [] : tenant.services;
  const missing = PRODUCT_ORDER.filter((p) => !dated.some((s) => s.service === p)) as ServiceId[];
  const add = async (terms: ServiceTerms) => {
    if (!token || !adding) return;
    setBusy(true);
    try {
      await setOwnerService(token, tenant.id, adding, terms);
      setAdding(null);
      onDone();
    } catch (e) {
      onError(e);
    } finally {
      setBusy(false);
    }
  };
  // the customer's other services with their branches: the bundle discount of the smart price counts them
  const othersThan = (service: ServiceId): Partial<Record<ServiceId, number>> =>
    Object.fromEntries(dated.filter((x) => x.service !== service && x.state !== "expired")
      .map((x) => [x.service, x.sites_limit ?? 1]));
  return (
    <section className="card adm-card" aria-labelledby="subs-h">
      <h2 id="subs-h" className="card-title"><Icon name="calendar" />{t("owner.tab.subscription")}</h2>
      {dated.length > 0 ? (
        <ul className="sub-lines">
          {dated.map((s) => <ServiceLine key={s.service} tenant={tenant.id} s={s} onDone={onDone} onError={onError}
            others={othersThan(s.service)} />)}
        </ul>
      ) : <p className="muted small">{tenant.legacy ? t("owner.legacyHint") : t("owner.noServices")}</p>}
      {adding ? (
        <div className="tenant-add">
          <h3>{t("owner.addService", { service: t(`svc.${adding}.name` as MsgKey) })}</h3>
          <TermsForm busy={busy} onCancel={() => setAdding(null)} onSave={(x) => void add(x)} service={adding} others={othersThan(adding)}
            initial={{ starts_on: inDays(0), ends_on: inDays(365), plan: "standard", grace_days: 14, billing: "monthly" }} />
        </div>
      ) : missing.length > 0 && !tenant.platform && (
        <div className="tenant-add-row">
          <span className="muted small">{t("owner.addLabel")}</span>
          {missing.map((p) => (
            <button key={p} type="button" className="btn btn-sm btn-outline" onClick={() => setAdding(p)}>
              <Icon name="plus" size={14} />{t(`svc.${p}.name` as MsgKey)}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}

/** One hospital in the list: who and how big, its services' states, and the way to its own page. */
function TenantCard({ tenant }: { tenant: OwnerTenant }) {
  const t = useT();
  const dated = tenant.legacy ? [] : tenant.services;
  return (
    <article className="card tenant-card" aria-labelledby={`t-${tenant.id}`}>
      <header className="tenant-head">
        <div>
          <h2 id={`t-${tenant.id}`} dir="auto">{tenant.name}</h2>
          <span className="muted small">{tenant.kind && <>{t(`org.kind.${tenant.kind}` as MsgKey)} · </>}<bdi dir="ltr">{tenant.id}</bdi>
            {tenant.platform && <> · {t("owner.platformTenant")}</>}
            {tenant.legacy && !tenant.platform && <> · {t("owner.legacy")}</>}</span>
        </div>
        <ul className="tenant-facts">
          <li><Icon name="users" size={16} />{t("owner.people", { n: tenant.people })}</li>
          {tenant.admins.some((a) => !a.has_email) && <li className="is-warn"><Icon name="alert" size={16} />{t("owner.adminNoEmail")}</li>}
          {tenant.model?.candidate && tenant.model.passed && <li className="is-warn"><Icon name="model" size={16} />{t("owner.model.ready")}</li>}
          <li><Icon name="folder" size={16} />{t("owner.usage", { files: tenant.usage.files, claims: tenant.usage.claims, dictations: tenant.usage.dictations })}</li>
        </ul>
      </header>
      {dated.length > 0 && (
        <p className="tenant-phases">
          {dated.map((s) => <span key={s.service} className="tenant-phase">{t(`svc.${s.service}.name` as MsgKey)} <Phase state={s.state} /></span>)}
        </p>
      )}
      {!tenant.platform && (
        <Link to={`/owner/hospitals/${encodeURIComponent(tenant.id)}`} className="go-link">
          {t("owner.manage")}<Icon name="arrow" flip size={16} />
        </Link>
      )}
    </article>
  );
}

function NewTenant({ onMade, onError }: { onMade: (name: string, made: MadeInvitation | null) => void; onError: (e: unknown) => void }) {
  const t = useT();
  const { token } = useAuth();
  const [form, setForm] = useState({ id: "", name: "", display: "", email: "", kind: "hospital" as OrgKind });
  const [picked, setPicked] = useState<ServiceId[]>(["recovery"]);
  const [dates, setDates] = useState({ starts_on: inDays(0), ends_on: inDays(365), plan: "standard" as ServiceTerms["plan"] });
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setBusy(true);
    try {
      const made = await createOwnerTenant(token, {
        id: form.id.trim().toLowerCase(), name: form.name.trim(), kind: form.kind,
        admin: { display_name: form.display.trim() || undefined, email: form.email.trim() },
        services: picked.map((service) => ({ service, ...dates, grace_days: 14 })),
      });
      setForm({ id: "", name: "", display: "", email: "", kind: "hospital" });
      onMade(made.name, made.invitation ?? null);
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  }
  const ready = form.id.trim().length >= 2 && form.name.trim() && /.+@.+\..+/.test(form.email.trim());
  return (
    <section className="card new-tenant" aria-labelledby="nt-h">
      <h2 id="nt-h" className="card-title"><Icon name="building" />{t("owner.new")}</h2>
      <form className="auth-form" onSubmit={(e) => void submit(e)}>
        <div className="nt-grid">
          <label className="field"><span>{t("owner.new.name")}</span><input dir="auto" value={form.name} onChange={(e) => set({ name: e.target.value })} required /></label>
          <label className="field"><span>{t("org.kind")}</span>
            <select value={form.kind} onChange={(e) => set({ kind: e.target.value as OrgKind })}>
              {ORG_KINDS.map((k) => <option key={k} value={k}>{t(`org.kind.${k}` as MsgKey)}</option>)}
            </select></label>
          <div className="field">
            <label htmlFor="nt-code">{t("owner.new.code")}</label>
            <input id="nt-code" dir="ltr" placeholder="doha-clinic" aria-describedby="nt-code-hint" value={form.id} onChange={(e) => set({ id: e.target.value })} required />
            <small id="nt-code-hint" className="muted">{t("owner.new.codeHint")}</small>
          </div>
        </div>
        <fieldset className="nt-block">
          <legend>{t("owner.new.admin")}</legend>
          <p className="muted small">{t("owner.new.adminInvite")}</p>
          <div className="nt-grid">
            <label className="field"><span>{t("adm.inv.email")}</span><input dir="ltr" type="email" value={form.email} onChange={(e) => set({ email: e.target.value })} required /></label>
            <label className="field"><span>{t("users.displayName")}</span><input dir="auto" value={form.display} onChange={(e) => set({ display: e.target.value })} /></label>
          </div>
        </fieldset>
        <fieldset className="nt-block">
          <legend>{t("owner.new.services")}</legend>
          <div className="nt-services">
            {PRODUCT_ORDER.map((p) => (
              <label key={p} className={`nt-service${picked.includes(p as ServiceId) ? " is-on" : ""}`}>
                <input type="checkbox" checked={picked.includes(p as ServiceId)}
                  onChange={(e) => setPicked(e.target.checked ? [...picked, p as ServiceId] : picked.filter((x) => x !== p))} />
                <ServiceGlyph id={p} />
                <span>{t(`svc.${p}.name` as MsgKey)}</span>
              </label>
            ))}
          </div>
          <div className="nt-grid">
            <label className="field"><span>{t("owner.starts")}</span><input type="date" value={dates.starts_on} onChange={(e) => setDates({ ...dates, starts_on: e.target.value })} /></label>
            <label className="field"><span>{t("owner.ends")}</span><input type="date" value={dates.ends_on} onChange={(e) => setDates({ ...dates, ends_on: e.target.value })} /></label>
            <label className="field"><span>{t("owner.plan")}</span>
              <select value={dates.plan} onChange={(e) => setDates({ ...dates, plan: e.target.value as ServiceTerms["plan"] })}>
                {PLANS.map((p) => <option key={p} value={p}>{t(`owner.plan.${p}` as MsgKey)}</option>)}
              </select></label>
          </div>
        </fieldset>
        <button type="submit" className="btn btn-gold" disabled={busy || !ready || dates.ends_on < dates.starts_on}>{t("owner.new.create")}</button>
      </form>
    </section>
  );
}

/**
 * Teriaq's owner console: every hospital, the services each one pays for and until when, who can be told, and the
 * reminders. Only for an admin of the platform tenant who came through the admin sign-in.
 */
export function OwnerTenantsPage() {
  const t = useT();
  const { token } = useAuth();
  const [tenants, setTenants] = useState<OwnerTenant[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [due, setDue] = useState<{ tenant_id: string; service: ServiceId; kind: string }[] | null>(null);
  const [invited, setInvited] = useState<MadeInvitation | null>(null);

  const load = useCallback(() => {
    if (token) listOwnerTenants(token).then((r) => setTenants(r.tenants)).catch(setError);
  }, [token]);
  useEffect(load, [load]);
  const fail = (e: unknown) => { setNote(null); setError(e); };
  const done = (msg?: string) => { setError(null); setNote(msg ?? t("users.saved")); load(); };

  const counts = useMemo(() => {
    const hospitals = (tenants ?? []).filter((x) => !x.platform);
    const subs = hospitals.flatMap((x) => (x.legacy ? [] : x.services));
    return {
      hospitals: hospitals.length,
      active: subs.filter((s) => s.state === "active" || s.state === "trial").length,
      ending: subs.filter((s) => (s.state === "active" || s.state === "trial") && s.days_left != null && s.days_left <= 30).length,
      ended: subs.filter((s) => s.state === "grace" || s.state === "expired" || s.state === "suspended").length,
    };
  }, [tenants]);

  async function reminders(send: boolean) {
    if (!token) return;
    try {
      const r = await runReminders(token, !send);
      if (send) { setDue(null); done(t("owner.reminders.sent", { n: r.due.length })); } else setDue(r.due);
    } catch (e) {
      fail(e);
    }
  }

  const message = error == null ? null : codeMessage(error, t) ?? errorMessage(error, t);
  return (
    <section aria-labelledby="owner-h" className="owner">
      <header className="owner-head">
        <div>
          <h1 id="owner-h">{t("owner.title")}</h1>
          <p className="lede">{t("owner.lede")}</p>
        </div>
        <span className="row-actions" style={{ marginTop: 0 }}>
          <button type="button" className="btn btn-outline" onClick={() => void reminders(false)}><Icon name="letter" size={16} />{t("owner.reminders")}</button>
          <button type="button" className="btn btn-gold" onClick={() => setCreating((c) => !c)} aria-expanded={creating}><Icon name="building" size={16} />{t("owner.new")}</button>
        </span>
      </header>
      <ErrorBanner message={message} />
      {note && <div className="banner banner-info" role="status">{note}</div>}
      {due && (
        <div className="card reminders-card" role="status">
          {due.length === 0 ? <p>{t("owner.reminders.none")}</p> : (
            <>
              <p>{t("owner.reminders.due", { n: due.length })}</p>
              <ul>{due.map((d) => <li key={`${d.tenant_id}-${d.service}`}><bdi dir="ltr">{d.tenant_id}</bdi> · {t(`svc.${d.service}.name` as MsgKey)} · {t(`owner.kind.${d.kind}` as MsgKey)}</li>)}</ul>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void reminders(true)}>{t("owner.reminders.send")}</button>
            </>
          )}
        </div>
      )}
      <div className="kpis owner-kpis">
        <div className="kpi"><span className="kpi-label">{t("owner.kpi.hospitals")}</span><span className="kpi-value">{counts.hospitals}</span></div>
        <div className="kpi"><span className="kpi-label">{t("owner.kpi.active")}</span><span className="kpi-value">{counts.active}</span></div>
        <div className="kpi"><span className="kpi-label">{t("owner.kpi.ending")}</span><span className={`kpi-value${counts.ending ? " is-gold" : ""}`}>{counts.ending}</span></div>
        <div className="kpi"><span className="kpi-label">{t("owner.kpi.ended")}</span><span className={`kpi-value${counts.ended ? " is-red" : ""}`}>{counts.ended}</span></div>
      </div>
      {invited && <ShowLink made={invited} onClose={() => setInvited(null)} />}
      {creating && <NewTenant onError={fail} onMade={(name, made) => { setCreating(false); setInvited(made); done(t("owner.new.made", { name })); }} />}
      {tenants === null ? <Spinner label={t("common.loading")} /> : (
        <div className="tenant-list" data-testid="tenants">
          {tenants.map((x) => <TenantCard key={x.id} tenant={x} />)}
        </div>
      )}
    </section>
  );
}
