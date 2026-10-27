import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Lang } from "../api/client";
import { ar } from "./ar";
import { en, type Messages, type MsgKey } from "./en";

export type { Lang, MsgKey };
export type Params = Record<string, string | number>;
export type Translator = ((key: MsgKey, params?: Params) => string) & { readonly lang: Lang };

export const LANGS: readonly Lang[] = ["en", "ar"];
export const DICTS: Record<Lang, Messages> = { en, ar };
export const DIR: Record<Lang, "ltr" | "rtl"> = { en: "ltr", ar: "rtl" };
export const STORAGE_KEY = "rcm.lang";

const isLang = (v: unknown): v is Lang => v === "en" || v === "ar";

/** Arabic first, whatever the browser's language: Teriaq is Arabic-first (the owner's choice, 2026-10-27). A visitor
 * who switches to English keeps English (the choice is stored). */
export function detectLang(): Lang {
  return "ar";
}

function readStored(): Lang | null {
  try {
    const v = window.localStorage.getItem(STORAGE_KEY);
    return isLang(v) ? v : null;
  } catch {
    return null;
  }
}

function writeStored(lang: Lang): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    // Storage can be blocked (private mode, policy); the choice then lasts for this session only.
  }
}

/**
 * Isolate interpolated values in RTL text so numbers, codes and Latin names keep their own
 * direction and do not reorder the surrounding Arabic sentence (FSI ... PDI).
 */
const isolate = (s: string) => `⁨${s}⁩`;

export function makeTranslator(lang: Lang): Translator {
  const dict = DICTS[lang];
  const translate = (key: MsgKey, params?: Params) =>
    (dict[key] ?? en[key] ?? key).replace(/\{(\w+)\}/g, (m, name: string) => {
      const v = params?.[name];
      if (v === undefined) return m;
      return lang === "ar" ? isolate(String(v)) : String(v);
    });
  return Object.assign(translate, { lang });
}

interface LangState {
  lang: Lang;
  dir: "ltr" | "rtl";
  setLang: (l: Lang) => void;
  t: Translator;
}

const LanguageContext = createContext<LangState>({
  lang: "en",
  dir: "ltr",
  setLang: () => {},
  t: makeTranslator("en"),
});

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => readStored() ?? detectLang());
  const t = useMemo(() => makeTranslator(lang), [lang]);

  useEffect(() => {
    const root = document.documentElement;
    root.lang = lang;
    root.dir = DIR[lang];
  }, [lang]);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    writeStored(l);
  }, []);

  const value = useMemo<LangState>(() => ({ lang, dir: DIR[lang], setLang, t }), [lang, setLang, t]);
  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>;
}

/** The browser tab's title: "<page> · Teriaq" (just "Teriaq" without a page), in the current language. */
export function useTitle(page?: string | null): void {
  const t = useContext(LanguageContext).t;
  useEffect(() => {
    document.title = page ? `${page} · ${t("app.title")}` : t("app.title");
  }, [page, t]);
}

/** Translate a dictionary key: `const t = useT(); t("nav.upload")`. */
export const useT = (): Translator => useContext(LanguageContext).t;
export const useLang = () => {
  const { lang, dir, setLang } = useContext(LanguageContext);
  return { lang, dir, setLang };
};

/** A name the server sends in both languages (`payer` + `payer_ar`): the Arabic one in Arabic when there is one. */
export const useNameIn = () => {
  const { lang } = useContext(LanguageContext);
  return (name: string, arabic?: string | null): string => (lang === "ar" && arabic ? arabic : name);
};

/** Translate `${prefix}.${value}` when the dictionary knows it, else show the raw value ("-" when empty). */
export function enumLabel(t: Translator, prefix: string, value?: string | null): string {
  if (!value) return "-";
  const key = `${prefix}.${value}`;
  return key in DICTS.en ? t(key as MsgKey) : value;
}
