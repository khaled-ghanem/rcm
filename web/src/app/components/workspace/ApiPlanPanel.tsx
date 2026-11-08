import { useEffect, useState, type FormEvent } from "react";
import { json, errorMessage } from "../../../shared/api/client";
import { useT } from "../../../shared/i18n";
import { useAuth } from "../../auth";
import { workspaceError, useWorkspaceText } from "./text";

type Row = { service: "prior_auth" | "claims"; used: number; reserved: number; monthly_limit: number | null; per_minute: number; max_lines: number; provider_id: string | null; enabled: boolean };
export function ApiPlanPanel({ tenant }: { tenant: string }) {
  const { token } = useAuth(); const t = useWorkspaceText(); const common = useT(); const ar = common.lang === "ar";
  const [rows, setRows] = useState<Row[]>([]); const [nonce, setNonce] = useState(0); const [error, setError] = useState<unknown>(null); const [busy, setBusy] = useState(false);
  const path = `/v1/owner/tenants/${encodeURIComponent(tenant)}`;
  useEffect(() => { const ctl = new AbortController(); if (token) void json<{ services: Row[]; plans: Row[] }>(path + "/api-usage", { signal: ctl.signal }, token).then((r) => setRows(r.plans.map((p) => ({ ...p, ...r.services.find((u) => u.service === p.service) })))).catch((e) => { if (!ctl.signal.aborted) setError(e); }); return () => ctl.abort(); }, [token, path, nonce]);
  async function save(event: FormEvent<HTMLFormElement>, service: string) {
    event.preventDefault(); setBusy(true); setError(null); const v = new FormData(event.currentTarget);
    try { await json(path + `/api-plans/${service}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ monthly_limit: v.get("monthly_limit") === "" ? null : Number(v.get("monthly_limit")), per_minute: Number(v.get("per_minute")), max_lines: Number(v.get("max_lines")), provider_id: v.get("provider_id") || null, enabled: v.has("enabled") }) }, token!); setNonce((n) => n + 1); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }
  return <section className="panel"><h3>{t("usage")}</h3><p className="muted">{ar ? "الحد فارغ يعني غير محدود صراحةً. إيقاف الخطة يمنع الفحص وإعادة استخدام النتائج المحفوظة. تغيير معرّف المنشأة يستلزم مفاتيح مطابقة." : "An empty limit explicitly means unlimited. Disabling the plan blocks checks and cached retries. Changing the provider requires matching keys."}</p>
    {error != null && <p role="alert">{workspaceError(error, common.lang === "ar") ?? errorMessage(error, common)}</p>}
    {(["prior_auth", "claims"] as const).map((service) => { const row = rows.find((r) => r.service === service); return <details key={`${service}-${nonce}`}><summary>{t(service)}: {row?.used ?? 0} / {row?.monthly_limit ?? t("unlimited")}</summary><form className="workspace-form" onSubmit={(e) => void save(e, service)}>
      <label>{t("limit")}<input name="monthly_limit" type="number" min={0} max={2000000000} defaultValue={row?.monthly_limit ?? ""} /></label>
      <label>{ar ? "الطلبات في الدقيقة للمؤسسة كلها" : "Requests per minute for the organization"}<input name="per_minute" type="number" min={1} max={100000} defaultValue={row?.per_minute ?? 600} required /></label>
      <label>{ar ? "أقصى بنود في الطلب الواحد" : "Maximum service lines per request"}<input name="max_lines" type="number" min={1} max={5000} defaultValue={row?.max_lines ?? 200} required /></label>
      <label>{t("provider")}<input name="provider_id" maxLength={100} defaultValue={row?.provider_id ?? ""} /></label>
      <label className="workspace-check"><input type="checkbox" name="enabled" defaultChecked={row?.enabled ?? true} />{ar ? "السماح بالاستخدام" : "Allow use"}</label><button className="btn" disabled={busy}>{ar ? "حفظ خطة الاستخدام" : "Save API plan"}</button>
    </form></details>; })}
  </section>;
}
