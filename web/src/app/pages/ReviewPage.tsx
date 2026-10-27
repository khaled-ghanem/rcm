import { useEffect, useState } from "react";
import { errorMessage, getReviewNames, type UnseenName } from "../../shared/api/client";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { SavedMappings } from "../components/MappingPanel";
import { enumLabel, useT } from "../../shared/i18n";

function fmtDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toISOString().slice(0, 16).replace("T", " ");
}

export function ReviewPage() {
  const { token } = useAuth();
  const t = useT();
  const [names, setNames] = useState<UnseenName[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!token) return;
    let live = true;
    getReviewNames(token, 100)
      .then((r) => live && setNames(r.names))
      .catch((e) => live && setError(e));
    return () => { live = false; };
  }, [token]);

  const fieldLabel = (f: string) => enumLabel(t, "review.field", f);

  return (
    <section aria-labelledby="review-h">
      <h1 id="review-h">{t("review.title")}</h1>
      <p className="lede">{t("review.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {!error && names === null && <Spinner label={t("review.loading")} />}
      {names !== null && names.length === 0 && <p className="muted" role="status">{t("review.empty")}</p>}
      {names !== null && names.length > 0 && (
        <div className="table-wrap">
          <table>
            <caption className="sr-only">{t("review.caption")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("review.colField")}</th>
                <th scope="col">{t("review.colName")}</th>
                <th scope="col" className="num">{t("review.colLines")}</th>
                <th scope="col">{t("review.colLastSeen")}</th>
              </tr>
            </thead>
            <tbody>
              {names.map((n) => (
                <tr key={`${n.field}|${n.name}`}>
                  <td>{fieldLabel(n.field)}</td>
                  <td dir="ltr">{n.name}</td>
                  <td className="num"><Ltr>{n.lines}</Ltr></td>
                  <td><Ltr>{fmtDate(n.last_seen)}</Ltr></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <SavedMappings />
    </section>
  );
}
