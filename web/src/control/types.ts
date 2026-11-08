export type Page = "overview" | "customers" | "usage" | "finance" | "servers" | "backups" | "alerts" | "audit" | "account";
export interface Deployment {
  id: string; name: string; environment: string; product: string; region: string; console_url: string | null;
  last_seen: string | null; stale: boolean; enabled: boolean;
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
