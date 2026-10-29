/**
 * Each person's role in each service (docs/access_model.md; the server's rcm.subscriptions.roles): the app shows a
 * button only when the role allows it (the server refuses anyway). Levels go from reading to the top role.
 */
import type { Me, ServiceId } from "./api/client";

export const SERVICE_LEVELS: Record<ServiceId, readonly string[]> = {
  recovery: ["viewer", "preparer", "approver"],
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
