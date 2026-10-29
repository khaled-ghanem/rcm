import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export function ErrorBanner({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div className="banner banner-error" role="alert">
      {message}
    </div>
  );
}

export function Warning({ children }: { children: ReactNode }) {
  return (
    <div className="banner banner-warn" role="status">
      {children}
    </div>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <p className="loading" role="status">
      <span className="spinner" aria-hidden="true" />
      {label}
    </p>
  );
}

/** Numbers, IDs and codes: always laid out left-to-right, even inside Arabic text. */
export function Ltr({ children }: { children: ReactNode }) {
  return (
    <bdi dir="ltr" className="ltr">
      {children}
    </bdi>
  );
}

/** A section that is closed until asked for. Native <details>: keyboard and screen-reader support come with it. */
export function Disclosure({ title, icon, badge, defaultOpen = false, children, testId }: {
  title: string;
  icon?: IconName;
  badge?: string | null;
  defaultOpen?: boolean;
  children: ReactNode;
  testId?: string;
}) {
  return (
    <details className="disclosure" open={defaultOpen} data-testid={testId}>
      <summary>
        {icon && <span className="disclosure-icon"><Icon name={icon} /></span>}
        <span className="disclosure-title">{title}</span>
        {badge ? <span className="disclosure-badge">{badge}</span> : null}
      </summary>
      <div className="disclosure-body">{children}</div>
    </details>
  );
}
