import type { AssignableService, ServiceId, ServiceRoles } from "../../../shared/api/client";
import { useT, type MsgKey } from "../../../shared/i18n";
import { SERVICE_LEVELS } from "../../../shared/roles";

export const TEMPLATES = ["claims_officer", "recovery_approver", "claims_physician", "clinician", "coder", "viewer"] as const;
const TEMPLATE_ROLES: Record<(typeof TEMPLATES)[number], ServiceRoles> = {
  claims_officer: { recovery: "preparer", claims: "user", prior_auth: "user", insights: "viewer" },
  recovery_approver: { recovery: "approver", claims: "viewer", insights: "user" },
  claims_physician: { recovery: "physician", documentation: "clinician", insights: "viewer" },
  clinician: { documentation: "clinician" },
  coder: { documentation: "coder", claims: "user", prior_auth: "user" },
  viewer: { recovery: "viewer", claims: "viewer", prior_auth: "viewer", documentation: "viewer", insights: "viewer" },
};

/** A template, kept to the organization's services. */
export function fromTemplate(name: (typeof TEMPLATES)[number], services: ServiceId[]): ServiceRoles {
  return Object.fromEntries(Object.entries(TEMPLATE_ROLES[name]).filter(([s]) => services.includes(s as ServiceId)));
}

/**
 * The person's role in each of the organization's services (docs/ARCHITECTURE.md, "Access model"): start from a template, then
 * change any service; "no access" leaves the service out.
 */
export function ServiceRolesEditor({ services, value, onChange, idPrefix }: {
  services: AssignableService[]; value: ServiceRoles; onChange: (v: ServiceRoles) => void; idPrefix: string;
}) {
  const t = useT();
  const ids = services.map((s) => s.service);
  return (
    <fieldset className="svc-roles">
      <legend>{t("roles.title")}</legend>
      <div className="svc-roles-templates">
        <span className="muted small">{t("roles.template")}</span>
        {TEMPLATES.map((name) => (
          <button key={name} type="button" className="btn btn-sm btn-quiet" onClick={() => onChange(fromTemplate(name, ids))}>
            {t(`roles.tpl.${name}` as MsgKey)}
          </button>
        ))}
      </div>
      {services.map((s) => (
        <label key={s.service} className="svc-roles-row" htmlFor={`${idPrefix}-${s.service}`}>
          <span>{t(`svc.${s.service}.name` as MsgKey)}
            {s.seats != null && <small className="muted"> · {t("users.services.seats", { used: s.used, seats: s.seats })}</small>}</span>
          <select id={`${idPrefix}-${s.service}`} value={value[s.service] ?? ""}
            onChange={(e) => {
              const next = { ...value };
              if (e.target.value) next[s.service] = e.target.value;
              else delete next[s.service];
              onChange(next);
            }}>
            <option value="">{t("roles.none")}</option>
            {SERVICE_LEVELS[s.service].map((r) => <option key={r} value={r}>{t(`roles.${r}` as MsgKey)}</option>)}
          </select>
        </label>
      ))}
    </fieldset>
  );
}

/** "Recovery: approver · Claim Check: user": what a person does where (an older account: its services). */
export function ServiceRoleChips({ value, legacy }: { value: ServiceRoles | null | undefined; legacy: ServiceId[] | null | undefined }) {
  const t = useT();
  if (!value) {
    if (!legacy) return <span className="muted small">{t("users.services.allShort")}</span>;
    return <span className="svc-chips">{legacy.map((s) => <span key={s} className="svc-chip">{t(`svc.${s}.name` as MsgKey)}</span>)}</span>;
  }
  const entries = Object.entries(value) as [ServiceId, string][];
  if (!entries.length) return <span className="muted small">{t("users.services.none")}</span>;
  return (
    <span className="svc-chips">
      {entries.map(([s, r]) => <span key={s} className="svc-chip">{t(`svc.${s}.name` as MsgKey)}: {t(`roles.${r}` as MsgKey)}</span>)}
    </span>
  );
}
