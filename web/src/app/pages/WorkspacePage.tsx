import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getBatches } from "../../shared/api/client";
import { getTriage, listClaims, type TriageSummary } from "../../shared/api/claims";
import { listEncounters, type EncounterRow } from "../../shared/api/dictation";
import { getIntelligence, type IntelKpis } from "../../shared/api/outcomes";
import { getWorklist, type WorklistSummary } from "../../shared/api/worklist";
import { Icon } from "../../shared/components/Icon";
import { useLang, useT, useTitle, type MsgKey } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";
import { SERVICES, productsOf, type Product } from "../../shared/products";
import { useAuth } from "../auth";

/** What one service has waiting: loading (undefined), unavailable (null), or what it found. */
type Load<T> = T | null | undefined;

interface Work {
  recovery: Load<TriageSummary>;
  prior_auth: Load<{ batchId: string; file: string; summary: WorklistSummary } | "none">;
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
      getTriage(token, { limit: 1 }).then((r) => set("recovery", r.summary)).catch(() => set("recovery", null));
    }
    if (has.has("prior_auth")) {
      getBatches(token, "audit").then(async (r) => {
        const latest = r.batches.find((b) => b.status === "done");
        if (!latest) return set("prior_auth", "none");
        const page = await getWorklist(token, latest.batch_id, { lang, page_size: 1, open_only: true });
        set("prior_auth", { batchId: latest.batch_id, file: latest.filename, summary: page.summary });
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

/**
 * The platform's first page: the person's services as a plain list, each with one sentence on what it has waiting
 * and the way into it. No figures in boxes: each service shows its numbers where the work is.
 */
export function WorkspacePage() {
  const t = useT();
  const fmt = useFmt();
  const { me } = useAuth();
  useTitle(t("app.workspace"));
  const services = productsOf(me?.products);
  const work = useWork(services);

  if (!services.length) {
    return (
      <div className="page">
        <section className="ws-empty">
          <h1>{t("ws.none.title")}</h1>
          <p className="lede">{t("ws.none.lede")}</p>
        </section>
      </div>
    );
  }

  /** The one sentence a service's row says: what waits there now, or that nothing does. */
  function status(id: Product): string {
    const n = fmt.num;
    const pending = (value: unknown) => (value === null ? t("ws.unavailable") : t("common.loading"));
    switch (id) {
      case "recovery": {
        const r = work.recovery;
        if (!r) return pending(r);
        return r.items === 0 ? t("ws.row.recovery.empty")
          : t("ws.row.recovery", { lines: n(r.items), ready: n(r.buckets.ready.items), paper: n(r.buckets.document.items) });
      }
      case "prior_auth": {
        const p = work.prior_auth;
        if (!p) return pending(p);
        if (p === "none") return t("ws.row.pa.empty");
        const open = Math.max(0, p.summary.requests - p.summary.corrected);
        return open === 0 ? t("ws.row.pa.clear", { file: p.file }) : t("ws.row.pa", { n: n(open), file: p.file });
      }
      case "claims": {
        const c = work.claims;
        if (!c) return pending(c);
        return c.drafts === 0 ? t("ws.row.claims.empty") : t("ws.row.claims", { n: n(c.drafts) });
      }
      case "documentation": {
        const d = work.documentation;
        if (!d) return pending(d);
        if (d.total === 0) return t("ws.row.doc.empty");
        if (d.toApprove + d.working === 0) return t("ws.row.doc.clear");
        if (d.working === 0) return t("ws.row.doc.approve", { approve: n(d.toApprove) });
        return d.toApprove === 0 ? t("ws.row.doc.working", { working: n(d.working) }) : t("ws.row.doc", { approve: n(d.toApprove), working: n(d.working) });
      }
      case "insights": {
        const k = work.insights;
        if (!k) return pending(k);
        return k === "none" ? t("ws.row.insights.empty") : t("ws.row.insights", { rate: fmt.pct(k.denial_rate), lines: n(k.lines) });
      }
    }
  }

  return (
    <div className="page workspace">
      <header className="ws-head">
        <h1>{t("app.workspace")}</h1>
        <p className="muted">{fmt.date(new Date().toISOString())} · <bdi>{me?.tenant_name ?? me?.tenant_id}</bdi></p>
      </header>
      <ul className="ws-list" data-testid="ws-list">
        {services.map((id) => (
          <li key={id} className="ws-row" data-testid={`ws-${id}`}>
            <Link to={SERVICES[id].home} className="ws-row-link">
              <span className="ws-row-name">{t(`svc.${id}.name` as MsgKey)}</span>
              <span className="ws-row-status" dir="auto">{status(id)}</span>
              <Icon name="chevron" size={16} flip />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
