import { useT } from "../../shared/i18n";

/** The slim footer of the platform: the rights, and that the payer decides (every result is advice). */
export function AppFooter() {
  const t = useT();
  return (
    <footer className="app-footer">
      <div className="app-footer-inner">
        <span>{t("footer.rights", { year: new Date().getFullYear() })}</span>
        <span>{t("footer.advisory")}</span>
      </div>
    </footer>
  );
}
