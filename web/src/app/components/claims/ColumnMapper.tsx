import { useState } from "react";
import type { ColumnChoice, MappingPreview } from "../../../shared/api/claims";
import { useT, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

/**
 * The column mapper's question (docs/recovery_change_plan.md, C2): which of the sheet's columns is each field, filled
 * in already; the person fixes what is wrong, picks the date order when the dates cannot tell, and names the layout so
 * the same sheet loads with no question next time. Names and phones were dropped before this screen; identifiers show
 * masked.
 */
export function ColumnMapper({ preview, fileName, busy, onConfirm, onCancel }: {
  preview: MappingPreview; fileName: string; busy: boolean;
  onConfirm: (choice: ColumnChoice) => void; onCancel: () => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const [fields, setFields] = useState<Record<string, string>>(preview.mapping);
  const [order, setOrder] = useState<"DMY" | "MDY" | "">(preview.date_order === "DMY" || preview.date_order === "MDY" ? preview.date_order : "");
  const [name, setName] = useState(fileName.replace(/\.(xlsx|csv)$/i, ""));
  const label = (f: string) => t(`map.field.${f}` as MsgKey);
  const sampleOf = (column: string | undefined) => {
    if (!column) return "";
    const field = Object.entries(preview.mapping).find(([, c]) => c === column)?.[0];
    return field ? preview.sample.map((r) => r[field]).filter(Boolean).slice(0, 2).join(" · ") : "";
  };
  const missing = preview.required.filter((f) => !fields[f]);
  const needAmount = preview.kind === "claims" && !fields.amount && !fields.unit_price;
  const needOrder = preview.date_order === "ambiguous" && !order;
  const shown = (f: string) => preview.required.includes(f) || Boolean(fields[f]) || preview.guessed.includes(f);
  const row = (f: string) => (
    <tr key={f} className={preview.guessed.includes(f) ? "is-guess" : undefined}>
      <th scope="row">{label(f)}{preview.required.includes(f) && <span aria-hidden="true"> *</span>}
        {preview.guessed.includes(f) && <span className="badge small">{t("map.guess")}</span>}</th>
      <td>
        <select value={fields[f] ?? ""} aria-label={label(f)} data-testid={`map-${f}`}
          onChange={(e) => setFields((x) => {
            const next = { ...x };
            if (e.target.value) next[f] = e.target.value; else delete next[f];
            return next;
          })}>
          <option value="">{t("map.none")}</option>
          {preview.columns.filter((c) => !preview.dropped.includes(c)).map((c) => <option key={c} value={c} dir="auto">{c}</option>)}
        </select>
      </td>
      <td className="muted small" dir="auto">{sampleOf(fields[f])}</td>
    </tr>
  );

  return (
    <section className="map-box" aria-labelledby="map-h" data-testid="column-mapper">
      <h3 id="map-h"><Icon name="sliders" />{t("map.title")}</h3>
      <p className="muted small">{t("map.lede", { rows: fmt.num(preview.rows), file: fileName })}</p>
      {preview.dropped.length > 0 && (
        <p className="small" data-testid="map-dropped"><Icon name="lock" size={14} /> {t("map.dropped", { cols: preview.dropped.join("، ") })}</p>
      )}
      <div className="table-wrap">
        <table className="map-table">
          <thead><tr><th>{t("map.ours")}</th><th>{t("map.theirs")}</th><th>{t("map.example")}</th></tr></thead>
          <tbody>{preview.fields.filter(shown).map(row)}</tbody>
        </table>
      </div>
      <Disclosure title={t("map.more")} icon="plus" testId="map-more">
        <table className="map-table"><tbody>{preview.fields.filter((f) => !shown(f) && f !== "national_id").map(row)}</tbody></table>
      </Disclosure>
      {preview.date_order === "ambiguous" && (
        <label className="field" data-testid="map-order">
          <span>{t("map.order")}</span>
          <select value={order} onChange={(e) => setOrder(e.target.value as "DMY" | "MDY" | "")}>
            <option value="">{t("map.orderPick")}</option>
            <option value="DMY">{t("map.dmy")}</option>
            <option value="MDY">{t("map.mdy")}</option>
          </select>
        </label>
      )}
      <label className="field">
        <span>{t("map.name")}</span>
        <input value={name} onChange={(e) => setName(e.target.value)} dir="auto" maxLength={120} />
      </label>
      {(missing.length > 0 || needAmount) && (
        <p className="banner banner-error" role="alert">{t("map.missing", { fields: [...missing, ...(needAmount ? ["amount"] : [])].map(label).join("، ") })}</p>
      )}
      <div className="row-actions">
        <button type="button" className="btn btn-primary" disabled={busy || missing.length > 0 || needAmount || needOrder}
          onClick={() => onConfirm({ fields, dateOrder: order || (preview.date_order === "ISO" ? "ISO" : undefined), profileName: name.trim() || undefined })}
          data-testid="map-confirm">{t("map.load")}</button>
        <button type="button" className="btn btn-quiet" disabled={busy} onClick={onCancel}>{t("map.cancel")}</button>
      </div>
      <p className="muted small"><Ltr>{preview.columns.length}</Ltr> {t("map.columnsNote")}</p>
    </section>
  );
}
