import { useLang, useT, type Lang } from "../i18n";

export function LanguageToggle() {
  const { lang, setLang } = useLang();
  const t = useT();
  const other: Lang = lang === "en" ? "ar" : "en";
  const name = t(`lang.name.${other}`);
  return (
    <button
      type="button"
      className="btn btn-quiet lang-toggle"
      lang={other}
      aria-label={t("lang.switchTo", { language: name })}
      onClick={() => setLang(other)}
    >
      {name}
    </button>
  );
}
