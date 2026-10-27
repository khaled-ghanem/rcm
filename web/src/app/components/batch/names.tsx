import { createContext, useContext, type ReactNode } from "react";
import { useLang } from "../../../shared/i18n";

/** English name -> Arabic name for the names of the open file (sent with the summary). */
const NameLabels = createContext<Readonly<Record<string, string>>>({});

export function NameLabelsProvider({ labels, children }: { labels: Record<string, string> | undefined; children: ReactNode }) {
  return <NameLabels.Provider value={labels ?? {}}>{children}</NameLabels.Provider>;
}

/** Name as the person should read it: the Arabic form in the Arabic interface when there is one, else the name itself. */
export function useNameLabel(): (name: string) => string {
  const { lang } = useLang();
  const labels = useContext(NameLabels);
  return (name) => (lang === "ar" ? labels[name] ?? name : name);
}
