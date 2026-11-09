/**
 * Each person's role in each service (docs/ARCHITECTURE.md, "Access model"; the server's rcm.subscriptions.roles): the app shows a
 * button only when the role allows it (the server refuses anyway). Levels go from reading to the top role.
 */
import type { Me, ServiceId } from "./api/client";

export const SERVICE_LEVELS: Record<ServiceId, readonly string[]> = {
  recovery: ["viewer", "preparer", "physician", "approver"],
  claims: ["viewer", "user"],
  prior_auth: ["viewer", "user"],
  documentation: ["viewer", "coder", "clinician"],
  insights: ["viewer", "user"],
};

/** The person's level in a service: -1 none, 0 reads, 1 changes, the last approves. */
export function levelIn(me: Me | null | undefined, service: ServiceId): number {
  if (!me) return -1;
  const levels = SERVICE_LEVELS[service];
  const role = me.service_roles?.[service];
  if (role) return levels.indexOf(role);
  if (me.service_roles && Object.keys(me.service_roles).length) return -1;  // the map is known and lacks it
  if (me.role === "viewer") return 0;
  return levels.length - 1;  // an older server or account: the role decides
}

export const canChange = (me: Me | null | undefined, service: ServiceId) => levelIn(me, service) >= 1;
export const canApprove = (me: Me | null | undefined, service: ServiceId) =>
  levelIn(me, service) === SERVICE_LEVELS[service].length - 1;

/** The Denial Recovery desks whose lines and packages the person decides (docs/services/recovery.md, C8): the
 * approver the specialist's, the claims physician the clinical one, an administrator both. The triage answers the same
 * from the server (`desks`), which is the one the screens use. */
export function desksOf(me: Me | null | undefined): ("specialist" | "physician")[] {
  if (!me) return [];
  if (me.role === "admin") return ["specialist", "physician"];
  const role = me.service_roles?.recovery;
  if (role) return role === "approver" ? ["specialist"] : role === "physician" ? ["physician"] : [];
  if (me.service_roles && Object.keys(me.service_roles).length) return [];
  return me.role === "viewer" ? [] : ["specialist", "physician"];
}
