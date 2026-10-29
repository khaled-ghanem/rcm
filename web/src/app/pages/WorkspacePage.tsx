import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { getBatches } from "../../shared/api/client";
import { getAgentSummary, getQueue, listClaims, type AgentSummary, type QueuePage } from "../../shared/api/claims";
import { listEncounters, type EncounterRow } from "../../shared/api/dictation";
import { getIntelligence, type IntelKpis } from "../../shared/api/outcomes";
import { getWorklist, type WorklistSummary } from "../../shared/api/worklist";
import { Icon } from "../../shared/components/Icon";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";
import { useLang, useT, useTitle, type MsgKey } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";
import { SERVICES, productsOf, type Product } from "../../shared/products";
import { useAuth } from "../auth";

/** What one service has waiting: loading (undefined), unavailable (null), or its numbers. */
type Load<T> = T | null | undefined;

interface Work {
  recovery: Load<{ queue: QueuePage; summary: AgentSummary }>;
  prior_auth: Load<{ batchId: string; summary: WorklistSummary } | "none">;
  claims: Load<{ drafts: number }>;
  documentation: Load<{ toApprove: number; working: number; total: number }>;
  insights: Load<IntelKpis | "none">;
}

/** Fetch what each of the person's services has waiting; each one on its own, so one failure leaves the others. */
function useWork(services: Product[]): Work {
  const { token } = useAuth();
  const { lang } = useLang();
  const [work, setWork] = useState<Work>({ recovery: undefined, prior_auth: undefined, claims: undefined, documentation: undefined, insights: undefined });
  const key = services.join(",");
  useEffect(() => {
    if (!token) return;
    let live = true;
    const set = <K extends keyof Work>(k: K, v: Work[K]) => { if (live) setWork((w) => ({ ...w, [k]: v })); };
    const has = new Set(key.split(","));
    if (has.has("recovery")) {
      Promise.all([getQueue(token, { limit: 1 }), getAgentSummary(token)])
        .then(([queue, summary]) => set("recovery", { queue, summary })).catch(() => set("recovery", null));
    }
    if (has.has("prior_auth")) {
      getBatches(token, "audit").then(async (r) => {
        const latest = r.batches.find((b) => b.status === "done");
        if (!latest) return set("prior_auth", "none");
        const page = await getWorklist(token, latest.batch_id, { lang, page_size: 1, open_only: true });
        set("prior_auth", { batchId: latest.batch_id, summary: page.summary });
      }).catch(() => set("prior_auth", null));
    }
    if (has.has("claims")) {
      listClaims(token, { state: "draft", limit: 1 }).then((r) => set("claims", { drafts: r.total })).catch(() => set("claims", null));
    }
    if (has.has("documentation")) {
      listEncounters(token).then((r) => {
        const rows: EncounterRow[] = r.encounters;
        set("documentation", {
          toApprove: rows.filter((e) => e.status === "draft").length,
          working: rows.filter((e) => e.status === "processing").length, total: rows.length,
        });
      }).catch(() => set("documentation", null));
    }
    if (has.has("insights")) {
      getIntelligence(token, lang).then((r) => set("insights", r.empty || !r.kpis ? "none" : r.kpis)).catch(() => set("insights", null));
    }
    return () => { live = false; };
  }, [token, lang, key]);
  return work;
}

function Card({ id, wide, children, action }: { id: Product; wide?: boolean; children: ReactNode; action: { to: string; label: string } }) {
  const t = useT();
  return (
    <article className={`ws-card${wide ? " is-wide" : ""}${id === "recovery" ? " is-gold" : ""}`} aria-labelledby={`ws-${id}`}>
      <header className="ws-card-head">
        <ServiceGlyph id={id} size="lg" />
        <h2 id={`ws-${id}`}>{t(`svc.${id}.name` as MsgKey)}</h2>
      </header>
      <div className="ws-card-body">{children}</div>
      <Link to={action.to} className="ws-card-action">{action.label}<Icon name="arrow" flip size={18} /></Link>
    </article>
  );
}

function Figure({ value, label, tone }: { value: string; label: string; tone?: "gold" | "red" | "green" }) {
  return (
    <div className={`ws-figure${tone ? ` is-${tone}` : ""}`}>
      <span className="ws-figure-value">{value}</span>
      <span className="ws-figure-label">{label}</span>
    </div>
  );
}

function Waiting() {
  const t = useT();
  return <p className="ws-wait" aria-busy="true">{t("common.loading")}</p>;
}

function Unavailable() {
  const t = useT();
  return <p className="ws-note"><Icon name="info" size={16} />{t("ws.unavailable")}</p>;
}

/**
 * The platform's first page: the person's services, each with what it has waiting today and the money involved, and
 * the way into it. Task first (what needs doing), money second; nothing to sell.
 */
export function WorkspacePage() {
  const t = useT();
  const fmt = useFmt();
  const { me } = useAuth();
  useTitle(t("app.workspace"));
  const services = productsOf(me?.products);
  const work = useWork(services);
  const name = (me?.name || me?.user || "").split(" ")[0];
  const hour = new Date().getHours();
  const canUpload = me?.role !== "viewer";
  const today = new Date().toISOString().slice(0, 10);

  if (!services.length) {
    return (
      <div className="page">
        <section className="ws-empty card">
          <Icon name="lock" size={28} />
          <h1>{t("ws.none.title")}</h1>
          <p className="lede">{t("ws.none.lede")}</p>
        </section>
      </div>
    );
  }

  const rec = work.recovery;
  const pa = work.prior_auth;
  const money = [
    rec ? { value: fmt.amount(rec.queue.at_stake), label: t("ws.money.stake"), tone: "gold" as const } : null,
    rec && rec.summary.recovered > 0 ? { value: fmt.amount(rec.summary.recovered), label: t("ws.money.recovered"), tone: "green" as const } : null,
    pa && pa !== "none" ? { value: fmt.amount(pa.summary.at_risk), label: t("ws.money.risk"), tone: "red" as const } : null,
    work.insights && work.insights !== "none" ? { value: fmt.amount(work.insights.amount_denied), label: t("ws.money.denied") } : null,
  ].filter((x): x is NonNullable<typeof x> => x !== null && x.value !== "0");

  const cards: Record<Product, () => ReactNode> = {
    recovery: () => (
      <Card id="recovery" wide action={{ to: SERVICES.recovery.home, label: t("ws.recovery.open") }}>
        {rec === undefined ? <Waiting /> : rec === null ? <Unavailable /> : rec.queue.total === 0 ? (
          <p className="ws-lede">{t("ws.recovery.empty")}</p>
        ) : (
          <>
            <div className="ws-figures">
              <Figure value={fmt.num(rec.queue.total)} label={t("ws.recovery.claims")} />
              <Figure value={fmt.amount(rec.queue.at_stake)} label={t("ws.recovery.stake")} tone="gold" />
              {(rec.summary.packages.draft ?? 0) > 0 && <Figure value={fmt.num(rec.summary.packages.draft ?? 0)} label={t("ws.recovery.drafts")} />}
            </div>
            {rec.queue.claims[0]?.deadline && rec.queue.claims[0].deadline >= today && (
              <p className="ws-note is-urgent"><Icon name="clock" size={16} />{t("ws.recovery.deadline", { date: fmt.date(rec.queue.claims[0].deadline) })}</p>
            )}
          </>
        )}
      </Card>
    ),
    prior_auth: () => (
      <Card id="prior_auth" action={pa && pa !== "none" ? { to: `/prior-auth/worklist/${pa.batchId}`, label: t("ws.pa.open") }
        : { to: canUpload ? "/upload?type=requests" : SERVICES.prior_auth.home, label: t(canUpload ? "ws.pa.upload" : "ws.open") }}>
        {pa === undefined ? <Waiting /> : pa === null ? <Unavailable /> : pa === "none" ? <p className="ws-lede">{t("ws.pa.empty")}</p> : (
          <div className="ws-figures">
            <Figure value={fmt.num(Math.max(0, pa.summary.requests - pa.summary.corrected))} label={t("ws.pa.toFix")} />
            <Figure value={fmt.amount(pa.summary.at_risk)} label={t("ws.pa.risk")} tone="red" />
          </div>
        )}
      </Card>
    ),
    claims: () => (
      <Card id="claims" action={{ to: SERVICES.claims.home, label: t("ws.claims.open") }}>
        {work.claims === undefined ? <Waiting /> : work.claims === null ? <Unavailable /> : work.claims.drafts === 0
          ? <p className="ws-lede">{t("ws.claims.empty")}</p>
          : <div className="ws-figures"><Figure value={fmt.num(work.claims.drafts)} label={t("ws.claims.drafts")} /></div>}
      </Card>
    ),
    documentation: () => (
      <Card id="documentation" action={{ to: SERVICES.documentation.home, label: t("ws.doc.open") }}>
        {work.documentation === undefined ? <Waiting /> : work.documentation === null ? <Unavailable /> : work.documentation.total === 0
          ? <p className="ws-lede">{t("ws.doc.empty")}</p>
          : work.documentation.toApprove + work.documentation.working === 0 ? <p className="ws-lede">{t("ws.doc.clear")}</p>
          : (
            <div className="ws-figures">
              {work.documentation.toApprove > 0 && <Figure value={fmt.num(work.documentation.toApprove)} label={t("ws.doc.toApprove")} />}
              {work.documentation.working > 0 && <Figure value={fmt.num(work.documentation.working)} label={t("ws.doc.working")} />}
            </div>
          )}
      </Card>
    ),
    insights: () => (
      <Card id="insights" action={{ to: SERVICES.insights.home, label: t("ws.insights.open") }}>
        {work.insights === undefined ? <Waiting /> : work.insights === null ? <Unavailable /> : work.insights === "none"
          ? <p className="ws-lede">{t("ws.insights.empty")}</p>
          : (
            <div className="ws-figures">
              <Figure value={fmt.amount(work.insights.amount_denied)} label={t("ws.insights.denied")} tone="red" />
              <Figure value={`${fmt.num(Math.round(work.insights.denial_rate * 1000) / 10)}%`} label={t("ws.insights.rate")} />
            </div>
          )}
      </Card>
    ),
  };

  return (
    <div className="page workspace">
      <header className="ws-head">
        <div>
          <p className="ws-date">{fmt.date(new Date().toISOString())} · <bdi>{me?.tenant_name ?? me?.tenant_id}</bdi></p>
          <h1>{t(hour < 12 ? "ws.morning" : "ws.evening", { name })}</h1>
          <p className="lede">{t("ws.lede")}</p>
        </div>
      </header>
      {money.length > 0 && (
        <section className="ws-money" aria-label={t("ws.money.label")}>
          {money.map((m) => <Figure key={m.label} value={m.value} label={m.label} tone={m.tone} />)}
          <span className="ws-money-unit">{t("ws.money.unit")}</span>
        </section>
      )}
      <div className="ws-grid">
        {services.map((id) => <div key={id} className={`ws-cell${id === "recovery" ? " is-wide" : ""}`}>{cards[id]()}</div>)}
      </div>
    </div>
  );
}
