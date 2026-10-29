import { useEffect, useState } from "react";
import {
  deleteAlias,
  errorMessage,
  getAliases,
  saveAlias,
  type Alias,
  type RefField,
  type UnresolvedName,
} from "../../shared/api/client";
import { canMapNames, useAuth } from "../auth";
import { useT, type MsgKey } from "../../shared/i18n";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { NameCombobox } from "./NameCombobox";

const rowKey = (u: Pick<UnresolvedName, "field" | "name">) => `${u.field}|${u.name}`;
const fieldLabel = (field: RefField): MsgKey => `review.field.${field}` as MsgKey;

interface RowState {
  target: string;
  status: "idle" | "saving" | "saved";
}

function initialRows(unresolved: UnresolvedName[]): Record<string, RowState> {
  return Object.fromEntries(unresolved.map((u) => [rowKey(u), { target: u.suggestions[0] ?? "", status: "idle" as const }]));
}

interface Props {
  unresolved: UnresolvedName[];
  /** Start scoring with the mappings saved so far. */
  onScore: () => void;
  busy?: boolean;
  /** Overrides for use outside the upload flow (e.g. on a finished batch). */
  title?: string;
  lede?: string;
  note?: string;
  scoreLabel?: string;
}

/** Lets an operator match names in an upload to names the model knows, before the file is scored. */
export function MappingPanel({ unresolved, onScore, busy = false, title, lede, note, scoreLabel }: Props) {
  const { token, me } = useAuth();
  const t = useT();
  const canSave = canMapNames(me?.role);
  const [rows, setRows] = useState<Record<string, RowState>>(() => initialRows(unresolved));
  const [error, setError] = useState<unknown>(null);

  // A new check result replaces the rows.
  useEffect(() => setRows(initialRows(unresolved)), [unresolved]);

  const patch = (key: string, next: Partial<RowState>) =>
    setRows((r) => ({ ...r, [key]: { ...r[key], ...next } }));

  async function save(u: UnresolvedName) {
    const key = rowKey(u);
    const target = rows[key]?.target.trim();
    if (!token || !target) return;
    patch(key, { status: "saving" });
    setError(null);
    try {
      await saveAlias(token, { field: u.field, source: u.name, target });
      patch(key, { status: "saved" });
    } catch (e) {
      patch(key, { status: "idle" });
      setError(e);
    }
  }

  return (
    <section className="mapping-panel" aria-labelledby="mapping-h" data-testid="mapping-panel">
      <h2 id="mapping-h">{title ?? t("mapping.title")}</h2>
      <p className="lede">{lede ?? t("mapping.lede")}</p>
      {!canSave && <p className="muted small">{t("mapping.readOnly")}</p>}
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      <table className="table mapping-table">
        <caption className="sr-only">{t("mapping.caption")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("review.colField")}</th>
            <th scope="col">{t("mapping.colSource")}</th>
            <th scope="col">{t("review.colLines")}</th>
            {canSave && <th scope="col">{t("mapping.colMapTo")}</th>}
          </tr>
        </thead>
        <tbody>
          {unresolved.map((u) => {
            const key = rowKey(u);
            const row = rows[key] ?? { target: "", status: "idle" as const };
            const id = `map-${key.replace(/\W+/g, "-")}`;
            return (
              <tr key={key} data-testid="mapping-row">
                <td>{t(fieldLabel(u.field))}</td>
                <td dir="auto">{u.name}</td>
                <td><Ltr>{u.lines}</Ltr></td>
                {canSave && (
                  <td className="mapping-target">
                    <NameCombobox
                      id={id}
                      field={u.field}
                      value={row.target}
                      ariaLabel={t("mapping.mapTo", { name: u.name })}
                      showHint={false}
                      onChange={(v) => patch(key, { target: v, status: "idle" })}
                    />
                    {row.status === "saved" ? (
                      <span className="badge" role="status">{t("mapping.saved")}</span>
                    ) : (
                      <button
                        type="button"
                        className="btn"
                        disabled={row.status === "saving" || row.target.trim() === ""}
                        aria-label={t("mapping.saveFor", { name: u.name })}
                        onClick={() => void save(u)}
                      >
                        {row.status === "saving" ? t("mapping.saving") : t("mapping.save")}
                      </button>
                    )}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="muted small">{note ?? t("mapping.unmappedNote")}</p>
      <div className="form-actions">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={onScore}>{scoreLabel ?? t("mapping.score")}</button>
      </div>
    </section>
  );
}

/** The tenant's saved mappings, with a delete button for operators. */
export function SavedMappings() {
  const { token, me } = useAuth();
  const t = useT();
  const canDelete = canMapNames(me?.role);
  const [aliases, setAliases] = useState<Alias[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  // The list is a convenience: when it cannot be loaded the section is simply left out.
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    if (!token) return;
    let live = true;
    getAliases(token)
      .then((r) => live && setAliases(r.aliases))
      .catch(() => live && setLoadFailed(true));
    return () => {
      live = false;
    };
  }, [token]);

  async function remove(a: Alias) {
    if (!token) return;
    setError(null);
    try {
      await deleteAlias(token, a.id);
      setAliases((list) => (list ?? []).filter((x) => x.id !== a.id));
    } catch (e) {
      setError(e);
    }
  }

  if (loadFailed) return null;
  return (
    <section className="saved-mappings" aria-labelledby="saved-mappings-h">
      <h3 id="saved-mappings-h">{t("mapping.savedTitle")}</h3>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {aliases === null && <Spinner label={t("mapping.loading")} />}
      {aliases?.length === 0 && <p className="muted">{t("mapping.empty")}</p>}
      {aliases && aliases.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th scope="col">{t("review.colField")}</th>
              <th scope="col">{t("mapping.colSource")}</th>
              <th scope="col">{t("mapping.colTarget")}</th>
              {canDelete && <th scope="col"><span className="sr-only">{t("mapping.delete")}</span></th>}
            </tr>
          </thead>
          <tbody>
            {aliases.map((a) => (
              <tr key={String(a.id)} data-testid="alias-row">
                <td>{t(fieldLabel(a.field))}</td>
                <td dir="auto">{a.source}</td>
                <td dir="auto">{a.target}</td>
                {canDelete && (
                  <td>
                    <button type="button" className="btn btn-quiet" aria-label={t("mapping.deleteFor", { name: a.source })} onClick={() => void remove(a)}>
                      {t("mapping.delete")}
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
