import { DICTS, useLang, useT, type MsgKey } from "../../shared/i18n";
import officialNames from "../data/nphies_reasons.json";
import { Ltr } from "../../shared/components/Common";

export const FAMILIES = ["MN", "SE", "CV", "BE", "AD"] as const;

/** Display name of a reason family ("MN" -> "Medical necessity"); unknown values are shown as sent. */
export function useFamilyName(): (family: string) => string {
  const t = useT();
  return (family) => {
    const key = `reason.family.${family}`;
    return key in DICTS.en ? t(key as MsgKey) : family;
  };
}

type OfficialNames = Record<string, { en: string; ar: string }>;

/** Official NPHIES name of a sub-code in the current language; null when the dictionary does not know the code. */
export function useOfficialName(): (code: string | null | undefined) => string | null {
  const { lang } = useLang();
  return (code) => {
    const entry = (officialNames as OfficialNames)[(code ?? "").toUpperCase()];
    return entry ? (entry[lang] || entry.en || null) : null;
  };
}

/** Colour-coded family dot with the sub-code, e.g. "MN-1-1". The family name is always written out. */
export function ReasonTag({ family, code, showName = true }: { family: string | null; code?: string | null; showName?: boolean }) {
  const name = useFamilyName();
  const official = useOfficialName();
  if (!family && !code) return <span className="muted">-</span>;
  const fam = family ?? (code ?? "").split("-")[0];
  const showCode = code && code !== fam;
  return (
    <span className="reason-tag" title={official(code) ?? undefined}>
      <span className={`fam-dot fam-${fam}`} aria-hidden="true" />
      <span className="reason-tag-text">
        {showName && <span className="reason-tag-name">{name(fam)}</span>}
        {showCode && <span className="reason-tag-code"><Ltr>{code}</Ltr></span>}
      </span>
    </span>
  );
}

/** Labelled reason type for the line drawer. */
export function ReasonBadge({ family, code }: { family: string; code?: string | null }) {
  const t = useT();
  const name = useFamilyName();
  const official = useOfficialName();
  const officialName = code && code !== family ? official(code) : null;
  return (
    <p className="reason-badge" data-testid="reason-badge">
      <span className="muted small">{t("result.reasonType")}</span>
      <span className="badge">
        <span className={`fam-dot fam-${family}`} aria-hidden="true" />
        {name(family)}
      </span>
      {code && code !== family && <span className="badge badge-neutral"><Ltr>{code}</Ltr></span>}
      {officialName && <span className="small" data-testid="reason-official-name">{officialName}</span>}
    </p>
  );
}
