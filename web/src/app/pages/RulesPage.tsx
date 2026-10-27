import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { errorMessage } from "../../shared/api/client";
import {
  createRule, getRule, getRulesMeta, listRules, measureVersion, saveDraft, versionAction,
  type Pack, type RuleDefinition, type RuleDetail, type RuleStats, type RuleStatus, type RuleSummary, type RuleVersion,
  type RulesMeta, type VersionAction,
} from "../../shared/api/rules";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { EMPTY_RULE, NO_VALUE_OPS, RuleEditor, valueText } from "../components/rules/RuleEditor";
import { enumLabel, useLang, useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

const PACKS: readonly (Pack | null)[] = [null, "national", "payer", "learned", "custom"];
const POLL_MS = 2000;
// what a version in each status may do next (rcm/rules/store.py VERSION_ACTIONS); any version but a retired one can be measured
const NEXT: Record<RuleStatus, VersionAction[]> = {
  draft: ["retire"], measured: ["approve", "retire"], approved: ["activate", "retire"],
  active: ["pause"], paused: ["activate", "retire"], retired: [],
};

function titleOf(r: { title: string | null; title_ar: string | null }, lang: string) {
  return (lang === "ar" && r.title_ar) || r.title || "";
}

function StatusPill({ status }: { status: RuleStatus }) {
  const t = useT();
  return <span className={`pill status-pill-${status}`}>{enumLabel(t, "ruleStatus", status)}</span>;
}

function PackPill({ pack }: { pack: Pack }) {
  const t = useT();
  return <span className={`pill pack-${pack}`}>{enumLabel(t, "pack", pack)}</span>;
}

function Effect({ stats }: { stats: RuleStats }) {
  const t = useT();
  const fmt = useFmt();
  const pct = (p: number | null | undefined) => (p == null ? "-" : fmt.pct(p));
  const sim = stats.simulation;
  return (
    <section className="effect" aria-labelledby="effect-h">
      <h3 id="effect-h" className="section-label">
        {t("rules.effect")}{stats.history ? <span className="muted small"> · {t("rules.effect.months", { n: stats.history.months.length })}</span> : null}
      </h3>
      <dl className="facts">
        <div><dt>{t("rules.precision")}</dt><dd><Ltr>{pct(stats.precision)}</Ltr></dd></div>
        <div><dt>{t("rules.vsBase", { base: pct(stats.base_rate) })}</dt><dd><Ltr>{stats.lift != null ? `×${fmt.num(Math.round(stats.lift * 100) / 100)}` : "-"}</Ltr></dd></div>
        <div><dt>{t("rules.lines")}</dt><dd><Ltr>{fmt.num(stats.support ?? 0)}</Ltr></dd></div>
        {stats.added && <div><dt>{t("rules.added")}</dt><dd><Ltr>{fmt.num(stats.added.lines)} · {pct(stats.added.precision)}</Ltr></dd></div>}
      </dl>
      {stats.verdict && <p className={`verdict-note verdict-${stats.verdict}`}>{enumLabel(t, "ruleVerdict", stats.verdict)}</p>}
      {sim && (
        <div className="sim">
          <h4>{t("rules.sim")}</h4>
          <table>
            <thead><tr><th scope="col" /><th scope="col">{t("rules.sim.now")}</th><th scope="col">{t("rules.sim.after")}</th></tr></thead>
            <tbody>
              <tr><th scope="row">{t("rules.sim.share")}</th><td><Ltr>{pct(sim.current.alert_share)}</Ltr></td><td><Ltr>{pct(sim.warning.alert_share)}</Ltr></td></tr>
              <tr><th scope="row">{t("rules.sim.precision")}</th><td><Ltr>{pct(sim.current.alert_precision)}</Ltr></td><td><Ltr>{pct(sim.warning.alert_precision)}</Ltr></td></tr>
            </tbody>
          </table>
        </div>
      )}
      {(stats.by_payer?.length ?? 0) > 0 && (
        <details className="disclosure">
          <summary><span className="disclosure-title">{t("rules.byPayer")}</span></summary>
          <div className="disclosure-body table-wrap">
            <table>
              <thead><tr><th scope="col">{t("rules.payer")}</th><th scope="col" className="num">{t("rules.lines")}</th><th scope="col" className="num">{t("rules.precision")}</th></tr></thead>
              <tbody>
                {stats.by_payer!.map((g) => (
                  <tr key={g.name}><th scope="row"><bdi>{g.name}</bdi></th><td className="num"><Ltr>{fmt.num(g.lines)}</Ltr></td><td className="num"><Ltr>{pct(g.precision)}</Ltr></td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}

function Logic({ definition }: { definition: RuleDefinition }) {
  const t = useT();
  const { lang } = useLang();
  const scope = definition.scope;
  return (
    <section aria-labelledby="logic-h">
      <h3 id="logic-h" className="section-label">{t("rules.logic")}</h3>
      <ol className="logic-list">
        {definition.when.all.map((c, i) => (
          <li key={i}>
            <span className="cond-lead">{i === 0 ? t("rules.if") : t("rules.and")}</span>
            <Ltr>{c.field}</Ltr> <span className="op">{enumLabel(t, "op", c.op)}</span>{" "}
            {!NO_VALUE_OPS.has(c.op) && <code dir="ltr">{valueText(c.value)}</code>}
          </li>
        ))}
        <li className="then">
          <span className="cond-lead">{t("rules.then")}</span>
          {enumLabel(t, "ruleAction", definition.action)}{definition.chi_code ? <> · <Ltr>{definition.chi_code}</Ltr></> : null}
          <p className="muted">{(lang === "ar" && definition.message_ar) || definition.message}</p>
        </li>
      </ol>
      <p className="muted small">
        {t("rules.scope")}: {scope?.payers?.length ? <bdi>{scope.payers.join(", ")}</bdi> : t("rules.scope.all")}
        {scope?.effective_from ? <> · {t("rules.scope.from")} <Ltr>{scope.effective_from}</Ltr></> : null}
        {scope?.effective_to ? <> · {t("rules.scope.to")} <Ltr>{scope.effective_to}</Ltr></> : null}
      </p>
    </section>
  );
}

function VersionBox({ rule, version, isAdmin, busy, onMeasure, onAction }: {
  rule: RuleDetail;
  version: RuleVersion;
  isAdmin: boolean;
  busy: boolean;
  onMeasure: () => void;
  onAction: (a: VersionAction) => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const running = version.measure_state === "running";
  const actions = [...NEXT[version.status]];
  if (version.status === "draft" && version.definition.validation) actions.unshift("approve");
  const canMeasure = version.status !== "retired";  // any version can be tested on history again
  return (
    <div className="version-box">
      <p className="small">
        {t("rules.version", { n: version.number })} · <StatusPill status={version.status} />
        {version.measured_at ? <span className="muted"> · {t("rules.measuredAt", { at: fmt.dateTime(version.measured_at) })}</span> : null}
      </p>
      {version.measure_state === "failed" && <p className="banner banner-error">{t("rules.measureFailed")}</p>}
      {running && <Spinner label={t("rules.measuring")} />}
      {version.stats ? <Effect stats={version.stats} /> : !running && <p className="muted">{t("rules.notMeasured")}</p>}
      {isAdmin && (
        <div className="form-actions">
          {canMeasure && <button type="button" className="btn btn-primary" disabled={busy || running} onClick={onMeasure}>{t("rules.measure")}</button>}
          {actions.map((a) => (
            <button key={a} type="button" className={a === "retire" ? "btn btn-quiet" : "btn"} disabled={busy || running} onClick={() => onAction(a)}>
              {enumLabel(t, "ruleDo", a)}
            </button>
          ))}
        </div>
      )}
      {rule.action === "hard" && version.status === "measured" && <p className="muted small">{t("rules.hardBar")}</p>}
    </div>
  );
}

/** Admin: the tenant's rules, what each would do on its own history, and its lifecycle (draft to active). */
export function RulesPage() {
  const { token, me } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const [params, setParams] = useSearchParams();
  const [rules, setRules] = useState<RuleSummary[] | null>(null);
  const [meta, setMeta] = useState<RulesMeta | null>(null);
  const [detail, setDetail] = useState<RuleDetail | null>(null);
  const [editing, setEditing] = useState<"new" | "edit" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const pack = (PACKS as readonly (string | null)[]).includes(params.get("pack")) ? (params.get("pack") as Pack) : null;
  const key = params.get("rule");
  const isAdmin = me?.role === "admin";

  const loadList = useCallback(() => {
    if (token) listRules(token, pack).then((r) => setRules(r.rules)).catch(setError);
  }, [token, pack]);
  useEffect(loadList, [loadList]);
  useEffect(() => {
    if (token) getRulesMeta(token).then(setMeta).catch(setError);
  }, [token]);
  const selectedKey = key ?? rules?.[0]?.key ?? null;
  const loadDetail = useCallback(() => {
    if (token && selectedKey) getRule(token, selectedKey).then(setDetail).catch(setError);
  }, [token, selectedKey]);
  useEffect(loadDetail, [loadDetail]);

  const latest = detail?.versions[detail.versions.length - 1] ?? null;
  const serving = detail?.versions.find((v) => v.status === "active" || v.status === "paused") ?? null;
  useEffect(() => {  // a measurement runs in the background: look again until it is done
    if (latest?.measure_state !== "running") return;
    const id = window.setTimeout(loadDetail, POLL_MS);
    return () => window.clearTimeout(id);
  }, [latest?.measure_state, detail, loadDetail]);

  const run = async (call: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await call();
      setError(null);
      loadDetail();
      loadList();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const pick = (k: string) => { setEditing(null); setParams((p) => { const n = new URLSearchParams(p); n.set("rule", k); return n; }); };
  const save = (definition: RuleDefinition, newPack: Pack) => void run(async () => {
    if (!token) return;
    if (editing === "new") {
      const made = await createRule(token, definition, newPack);
      pick(made.key);
    } else if (detail) {
      await saveDraft(token, detail.key, definition);
    }
    setEditing(null);
  });

  const counts = (rules ?? []).reduce<Record<string, number>>((acc, r) => ({ ...acc, [r.status]: (acc[r.status] ?? 0) + 1 }), {});
  return (
    <section aria-labelledby="rules-h" className="rules-studio">
      <div className="worklist-head">
        <div>
          <h1 id="rules-h">{t("nav.rules")}</h1>
          <p className="lede">{t("rules.lede")}</p>
          {rules && (
            <p className="small muted">
              {(["active", "paused", "draft", "measured", "approved"] as const).filter((s) => counts[s]).map((s, i) => (
                <span key={s}>{i ? " · " : ""}<Ltr>{fmt.num(counts[s])}</Ltr> {enumLabel(t, "ruleStatus", s)}</span>
              ))}
            </p>
          )}
        </div>
        {isAdmin && meta && <button type="button" className="btn btn-primary" onClick={() => setEditing("new")}>{t("rules.new")}</button>}
      </div>
      <ErrorBanner message={error ? errorMessage(error, t) : null} />
      <div className="kind-chips" role="group" aria-label={t("rules.pack")}>
        {PACKS.map((p) => (
          <button key={p ?? "all"} type="button" className={pack === p ? "kind-chip is-on" : "kind-chip"} aria-pressed={pack === p}
            onClick={() => setParams(p ? { pack: p } : {})}>
            {p ? enumLabel(t, "pack", p) : t("rules.allPacks")}
          </button>
        ))}
      </div>
      {!rules && !error && <Spinner label={t("common.loading")} />}
      {rules && (
        <div className="worklist-body">
          <ul className="request-list">
            {rules.map((r) => (
              <li key={r.key}>
                <button type="button" className={`request-item${selectedKey === r.key ? " is-selected" : ""}`}
                  aria-current={selectedKey === r.key ? "true" : undefined} onClick={() => pick(r.key)}>
                  <span className="request-item-main">
                    <span className="request-item-title">{titleOf(r, lang)}</span>
                    <span className="small"><StatusPill status={r.status} /> <PackPill pack={r.pack} /> <Ltr>{r.key}</Ltr></span>
                  </span>
                  {r.stats?.precision != null && <span className="request-item-amount"><Ltr>{fmt.pct(r.stats.precision)}</Ltr></span>}
                </button>
              </li>
            ))}
          </ul>
          <div>
            {editing && meta && (
              <RuleEditor meta={meta} isNew={editing === "new"} busy={busy} onCancel={() => setEditing(null)} onSave={save}
                initial={editing === "new" || !latest ? EMPTY_RULE : latest.definition} />
            )}
            {!editing && detail && latest && (
              <article className="card rule-detail" aria-labelledby="rule-h">
                <p className="small"><PackPill pack={detail.pack} /> <StatusPill status={detail.status} /></p>
                <h2 id="rule-h">{titleOf(detail, lang)}</h2>
                <p className="muted small"><Ltr>{detail.key}</Ltr>{detail.source ? <> · <bdi>{detail.source}</bdi></> : null}</p>
                <Logic definition={latest.definition} />
                {serving && serving !== latest && (
                  <>
                    <h3 className="section-label">{t("rules.serving")}</h3>
                    <VersionBox rule={detail} version={serving} isAdmin={isAdmin} busy={busy}
                      onMeasure={() => void 0} onAction={(a) => void run(() => versionAction(token!, detail.key, serving.number, a))} />
                    <h3 className="section-label">{t("rules.newer")}</h3>
                  </>
                )}
                <VersionBox rule={detail} version={latest} isAdmin={isAdmin} busy={busy}
                  onMeasure={() => void run(() => measureVersion(token!, detail.key, latest.number))}
                  onAction={(a) => void run(() => versionAction(token!, detail.key, latest.number, a))} />
                {isAdmin && latest.status !== "retired" && meta && (
                  <button type="button" className="link-btn" onClick={() => setEditing("edit")}>{t("rules.edit")}</button>
                )}
                {detail.events.length > 0 && (
                  <details className="disclosure">
                    <summary><span className="disclosure-title">{t("rules.events")}</span></summary>
                    <ul className="disclosure-body event-list">
                      {detail.events.map((e, i) => (
                        <li key={i} className="small">
                          <Ltr>{fmt.dateTime(e.at)}</Ltr> · {enumLabel(t, "ruleEvent", e.action)}
                          {e.version != null ? <> · {t("rules.version", { n: e.version })}</> : null} · <bdi>{e.user}</bdi>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </article>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
