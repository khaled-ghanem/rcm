export type Page = "overview" | "customers" | "entitlements" | "demoKeys" | "server" | "usage" | "finance" | "servers" | "backups" | "alerts" | "audit" | "account";
export interface Deployment {
  id: string; name: string; environment: string; product: string; region: string; console_url: string | null;
  last_seen: string | null; stale: boolean; enabled: boolean; entitlements_pulled_at?: string | null;
  snapshot: {
    release?: string; api_ready?: boolean; requests?: number; errors?: number;
    host?: { cpu_percent: number | null; memory_percent: number | null; disk_percent: number; disk_free_bytes: number };
    database?: { reachable: boolean; size_bytes: number; claims: number; packages: number; users: number };
    backup?: { state: string; last_success: string | null; last_restore_verified: string | null; replica_copies: number; size_bytes: number };
  };
}
export interface Usage { service: string; used: number; reserved: number; completed_requests: number; monthly_limit: number | null }
export interface UsageRow extends Usage { customer_id: string; period: string; observed_at: string }
export interface Customer {
  id: string; deployment_id: string; tenant_id: string; name: string; kind: string; members: number; seen_at: string;
  subscriptions: { service: string; state: string; ends_on: string | null; seats: number | null }[];
  usage: { period: string; services: Usage[] }; privacy: { open?: number; overdue?: number; completed?: number };
  activation: { service: string; event: string; occurred_at: string }[];
}
export interface Alert {
  fingerprint: string; deployment_id: string | null; code: string; severity: string; state: string;
  first_seen: string; last_seen: string; acknowledged_by: string | null;
}
export interface Money {
  currency: string; period: string; contracted_mrr_minor: number; invoiced_minor: number; collected_minor: number;
  outstanding_minor: number; recorded_costs_minor: number; net_cash_minor: number;
}
export interface Overview { finance: Money; deployments: Deployment[]; customers: number; alerts: Alert[]; notifications: { configured: boolean; pending: number } }
export interface Invoice {
  id: string; customer_id: string; number: string; period: string; amount_minor: number; collected_minor: number;
  outstanding_minor: number; due_on: string; state: string; description: string;
}
export interface Finance {
  summary: Money; invoices: Invoice[];
  contracts: { id: string; customer_id: string; reference: string; monthly_minor: number; starts_on: string; ends_on: string; status: string }[];
  costs: { id: string; period: string; category: string; amount_minor: number; reference: string }[];
}
export interface Audit { id: number; actor: string; action: string; object_id: string; occurred_at: string }
export type Service = "recovery" | "insights" | "prior_auth" | "claims" | "documentation";
export type KeyService = "prior_auth" | "claims" | "documentation";
export interface Organization { id: string; tenant_id: string; name: string; kind: string; status: "active" | "suspended"; created_at: string }
export interface ServiceSubscription {
  id: string; organization_id: string; service: Service; plan: "standard" | "enterprise";
  status: "trial" | "active" | "suspended" | "cancelled"; starts_on: string; ends_on: string; grace_days: number;
  seats: number | null; sites_limit: number | null; per_minute: number; monthly_limit: number | null; max_lines: number;
  provider_id: string | null; updated_at: string;
}
export interface ControlKey {
  id: string; organization_id: string; service: KeyService; name: string; prefix: string; role: "viewer" | "operator";
  expires_at: string; revoked_at: string | null; provider_id: string | null; created_by: string; created_at: string;
}
export interface DemoInvite {
  id: string; name: string; organization: string; email: string; prefix: string; state: "active" | "expired" | "revoked";
  expires_at: string; revoked_at: string | null; revoked_reason: string | null; created_by: string; created_at: string;
}
export type ServerActionName = "status" | "restart" | "backup" | "demo-reset" | "deploy" | "provision" | "retire" | "backups" | "restore-drill" | "purge-org";
export interface ServerAction {
  id: string; deployment: string; action: ServerActionName; tag: string; command_id: string | null; status: string;
  running: boolean; output: string; requested_by: string; requested_at: string; finished_at: string | null;
}
export interface ServerStatus {
  configured: boolean; error: string | null;
  instance: { id: string; state: string; type: string | null; launched_at: string | null } | null;
  deployments: { name: string; demo: boolean; running: ServerAction | null;
    report: { name: string; last_seen: string | null; release: string | null; api_ready: boolean | null; stale: boolean } | null }[];
  services?: ServiceStatus[];
}
export type ServiceKey = "recovery" | "insights" | "prior_auth" | "claims" | "documentation";
export interface ServiceStatus {
  service: ServiceKey; state: "not_deployed" | "deploying" | "running" | "retiring" | "retired" | "failed"; step: string;
  tag: string; error: string; hostname: string; prefix: string | null; subscribed: boolean; running: ServerAction | null;
  manual: { action: "add" | "remove"; hostname: string; origin: string; tunnel: string } | null;
}
export interface BackupFile { name: string; bytes: number; time: number }
export interface Drill { at: string; backup: string; ok: boolean; seconds: number; integrity: string; tables: number; missing: string[]; rows: number; live_rows: number }
export interface DeploymentData { name: string; backups: BackupFile[] | null; listed_at: string | null; last_drill: Drill | null; last_ok_drill: Drill | null }
export interface PurgeReceipt {
  id: string; deployment: string; tenant_id: string; organization_id: string; organization_name: string; reason: string;
  status: "running" | "done" | "failed"; tables: Record<string, number>; rows: number;
  files: { found?: number; removed?: number; failed?: number }; backups: { name: string; made: string; ages_out: string }[];
  host_backups: { name: string; time: number }[]; requested_by: string; requested_at: string; completed_at: string | null;
}
