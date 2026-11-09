import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { json } from "../../shared/api/client";
import { currentBranch, setCurrentBranch } from "../../shared/api/branchState";
import { Icon } from "../../shared/components/Icon";
import { useT } from "../../shared/i18n";
import { useAuth } from "../auth";

export interface MySite { id: number; name: string; city: string }
interface BranchState {
  /** The branch the workspace shows; null = all the branches the person sees. */
  branch: number | null;
  sites: MySite[];
  /** The person sees the whole hospital's data (an administrator, or someone not limited to branches). */
  all: boolean;
  setBranch: (id: number | null) => void;
}

const BranchContext = createContext<BranchState>({ branch: null, sites: [], all: true, setBranch: () => {} });
export const useBranch = () => useContext(BranchContext);

const storageKey = (tenant: string) => `rcm.branch.${tenant}`;

/**
 * Which branch the services show (docs/ARCHITECTURE.md, "Tenants and branches"). A person limited to one branch has it, without a choice;
 * otherwise the choice is remembered per hospital in this browser, and the page below starts again when it changes.
 */
export function BranchProvider({ children }: { children: ReactNode }) {
  const { token, me } = useAuth();
  const [sites, setSites] = useState<MySite[]>([]);
  const [all, setAll] = useState(true);
  const [branch, setBranchState] = useState<number | null>(currentBranch());
  const tenant = me?.tenant_id ?? "";

  useEffect(() => {
    if (!token || !tenant || me?.support || me?.user.startsWith("demo:")) return;
    let live = true;
    json<{ all: boolean; sites: MySite[] }>("/v1/me/sites", undefined, token).then((r) => {
      if (!live) return;
      setSites(r.sites);
      setAll(r.all);
      let kept: number | null = null;
      try {
        const raw = window.localStorage.getItem(storageKey(tenant));
        kept = raw ? Number(raw) : null;
      } catch {
        kept = null;
      }
      const pick = !r.all && r.sites.length === 1 ? r.sites[0].id : r.sites.some((s) => s.id === kept) ? kept : null;
      setCurrentBranch(pick);
      setBranchState(pick);
    }).catch(() => undefined);
    return () => { live = false; };
  }, [token, tenant, me?.support, me?.user]);

  const setBranch = useCallback((id: number | null) => {
    setCurrentBranch(id);
    setBranchState(id);
    try {
      if (id == null) window.localStorage.removeItem(storageKey(tenant));
      else window.localStorage.setItem(storageKey(tenant), String(id));
    } catch {
      // storage can be blocked; the choice then lasts for this page only
    }
  }, [tenant]);

  const value = useMemo(() => ({ branch, sites, all, setBranch }), [branch, sites, all, setBranch]);
  return <BranchContext.Provider value={value}>{children}</BranchContext.Provider>;
}

/** The pages under the switcher start again on another branch (their lists and figures are that branch's). */
export function BranchKeyed({ children }: { children: ReactNode }) {
  const { branch } = useBranch();
  return <div key={branch ?? "all"} className="branch-keyed">{children}</div>;
}

/** The switcher in the header: shown when the person can see more than one branch. */
export function BranchSwitcher({ compact = false }: { compact?: boolean }) {
  const t = useT();
  const { branch, sites, all, setBranch } = useBranch();
  if (sites.length === 0 || (!all && sites.length === 1)) {
    const only = !all && sites.length === 1 ? sites[0] : null;
    return only ? <span className="branch-chip" title={t("branch.yours")}><Icon name="building" size={14} /><bdi>{only.name}</bdi></span> : null;
  }
  return (
    <label className={`branch-switch${compact ? " is-compact" : ""}`}>
      <Icon name="building" size={16} />
      <span className="sr-only">{t("branch.label")}</span>
      <select aria-label={t("branch.label")} value={branch ?? ""} onChange={(e) => setBranch(e.target.value ? Number(e.target.value) : null)}>
        <option value="">{t(all ? "branch.all" : "branch.allMine")}</option>
        {sites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
    </label>
  );
}

/** On an upload page: which branch the file will belong to, with the choice right there (on a phone too). */
export function BranchNote() {
  const t = useT();
  const { branch, sites, all } = useBranch();
  if (sites.length === 0) return null;
  const chosen = sites.find((s) => s.id === branch);
  const choice = all || sites.length > 1;
  const warn = !chosen && !all;
  return (
    <div className={`branch-note${warn ? " is-warn" : ""}`} role={warn ? "status" : undefined}>
      <Icon name={warn ? "alert" : "building"} size={16} />
      <span>{chosen ? t("branch.uploadTo", { name: chosen.name }) : all ? t("branch.uploadAll") : t("branch.choose")}</span>
      {choice && <BranchSwitcher />}
    </div>
  );
}
