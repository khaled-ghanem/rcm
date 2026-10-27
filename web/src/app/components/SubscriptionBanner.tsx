import { useState } from "react";
import type { SubscriptionState } from "../../shared/api/client";
import { useAuth } from "../auth";
import { useT, type MsgKey } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";
import { Icon } from "../../shared/components/Icon";

const SOON = 14; // days before the end date from which the app says so

/** The one subscription to speak about: one in its grace days first, else the one ending soonest within SOON days. */
export function urgentSubscription(subs: SubscriptionState[] | undefined, shown: string[] | undefined): SubscriptionState | null {
  const mine = (subs ?? []).filter((s) => !shown || shown.includes(s.service));
  const grace = mine.filter((s) => s.state === "grace").sort((a, b) => (a.grace_until ?? "").localeCompare(b.grace_until ?? ""));
  if (grace.length) return grace[0];
  const ending = mine.filter((s) => (s.state === "active" || s.state === "trial") && s.days_left != null && s.days_left <= SOON)
    .sort((a, b) => (a.days_left ?? 0) - (b.days_left ?? 0));
  return ending[0] ?? null;
}

function storageKey(s: SubscriptionState): string {
  return `rcm.subNotice.${s.service}.${s.ends_on}.${s.state}`;
}

/**
 * A line under the header when a service the person uses is about to end or has ended (read-only): what, when, and
 * that renewal goes through Teriaq. It can be hidden for this browser session; it comes back on the next state.
 */
export function SubscriptionBanner() {
  const t = useT();
  const fmt = useFmt();
  const { me } = useAuth();
  const urgent = urgentSubscription(me?.subscriptions, me?.products);
  const [hidden, setHidden] = useState(() => {
    try {
      return urgent ? window.sessionStorage.getItem(storageKey(urgent)) === "1" : false;
    } catch {
      return false;
    }
  });
  if (!urgent || hidden) return null;
  const service = t(`svc.${urgent.service}.name` as MsgKey);
  const grace = urgent.state === "grace";
  const text = grace
    ? t("sub.banner.grace", { service, date: fmt.date(urgent.ends_on ?? ""), until: fmt.date(urgent.grace_until ?? "") })
    : urgent.days_left === 0
      ? t("sub.banner.today", { service })
      : t("sub.banner.ending", { service, days: urgent.days_left ?? 0, date: fmt.date(urgent.ends_on ?? "") });
  function hide() {
    setHidden(true);
    try {
      window.sessionStorage.setItem(storageKey(urgent!), "1");
    } catch {
      /* private window: hidden for this page only */
    }
  }
  return (
    <div className={`sub-banner${grace ? " is-grace" : ""}`} role="status">
      <div className="sub-banner-inner">
        <Icon name={grace ? "lock" : "clock"} size={18} />
        <p>{text} <span className="sub-banner-renew">{t("sub.banner.renew")}</span></p>
        <button type="button" className="btn btn-sm btn-quiet" onClick={hide}>{t("sub.banner.hide")}</button>
      </div>
    </div>
  );
}
