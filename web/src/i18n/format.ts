import { useMemo } from "react";
import type { Lang } from "../api/client";
import { useLang } from "./index";

// Latin digits in both languages (keeps codes, amounts and dates easy to compare with Excel);
// ar-EG is used because it groups numbers the Arabic way and keeps the Gregorian calendar.
const LOCALE: Record<Lang, string> = { en: "en-US-u-nu-latn", ar: "ar-EG-u-nu-latn" };

export interface Fmt {
  num: (n: number) => string;
  /** Whole riyals with grouping, no currency symbol (the unit is written next to it as "SAR"). */
  amount: (n: number) => string;
  /** 0..1 as a whole percentage, "<1%" for tiny non-zero shares. */
  pct: (share: number) => string;
  date: (iso: string | null | undefined) => string;
  dateTime: (iso: string | null | undefined) => string;
}

export function makeFmt(lang: Lang): Fmt {
  const locale = LOCALE[lang];
  const int = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 });
  const dec = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  const day = new Intl.DateTimeFormat(locale, { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
  const dayTime = new Intl.DateTimeFormat(locale, {
    year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
  });
  const parse = (iso: string | null | undefined) => {
    if (!iso) return null;
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? null : d;
  };
  return {
    num: (n) => (Number.isInteger(n) ? int.format(n) : dec.format(n)),
    amount: (n) => int.format(Math.round(n)),
    pct: (share) => {
      const v = share * 100;
      if (v > 0 && v < 1) return "<1%";
      return `${int.format(Math.round(v))}%`;
    },
    date: (iso) => {
      const d = parse(iso);
      return d ? day.format(d) : (iso ?? "-");
    },
    dateTime: (iso) => {
      const d = parse(iso);
      return d ? dayTime.format(d) : (iso ?? "-");
    },
  };
}

export function useFmt(): Fmt {
  const { lang } = useLang();
  return useMemo(() => makeFmt(lang), [lang]);
}
