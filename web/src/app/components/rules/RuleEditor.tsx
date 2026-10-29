import { useState, type FormEvent } from "react";
import type { Condition, Pack, RuleAction, RuleDefinition, RulesMeta } from "../../../shared/api/rules";
import { enumLabel, useT } from "../../../shared/i18n";

export const NO_VALUE_OPS = new Set(["is_true", "is_false", "is_null", "not_null"]);
const LIST_OPS = new Set(["in", "not_in"]);
const FAMILIES = ["MN", "SE", "CV", "BE", "AD"] as const;

/** A typed value from the builder's text: lists for in / not in, numbers when the text is a number. */
export function parseValue(op: string, text: string): unknown {
  if (NO_VALUE_OPS.has(op)) return undefined;
  const scalar = (s: string) => (/^-?\d+(\.\d+)?$/.test(s.trim()) ? Number(s.trim()) : s.trim());
  if (LIST_OPS.has(op)) return text.split(",").map((s) => s.trim()).filter(Boolean).map(scalar);
  return scalar(text);
}

export function valueText(value: unknown): string {
  if (value === undefined || value === null) return "";
  return Array.isArray(value) ? value.join(", ") : String(value);
}

/** Only the keys the server accepts (a stored definition can carry more). */
export function cleanDefinition(d: RuleDefinition): RuleDefinition {
  const scopePayers = d.scope?.payers?.filter(Boolean) ?? [];
  const scope = scopePayers.length || d.scope?.effective_from || d.scope?.effective_to
    ? { payers: scopePayers, effective_from: d.scope?.effective_from || null, effective_to: d.scope?.effective_to || null }
    : null;
  return {
    id: d.id.trim(), title: d.title.trim(), title_ar: d.title_ar?.trim() || null, family: d.family, action: d.action,
    message: d.message.trim(), message_ar: d.message_ar?.trim() || null, chi_code: d.chi_code?.trim() || null,
    when: { all: d.when.all.map((c) => (NO_VALUE_OPS.has(c.op) ? { field: c.field, op: c.op } : { field: c.field, op: c.op, value: c.value })) },
    scope, validation: Boolean(d.validation),
  };
}

export const EMPTY_RULE: RuleDefinition = {
  id: "AD-", title: "", title_ar: "", family: "AD", action: "soft", message: "", message_ar: "", chi_code: "",
  when: { all: [{ field: "", op: "eq", value: "" }] }, scope: null,
};

interface Props {
  meta: RulesMeta;
  initial: RuleDefinition;
  isNew: boolean;
  busy: boolean;
  onSave: (definition: RuleDefinition, pack: Pack) => void;
  onCancel: () => void;
}

/** If / and / then, in plain controls: each row is "field operator value"; every row must hold for the rule to fire. */
export function RuleEditor({ meta, initial, isNew, busy, onSave, onCancel }: Props) {
  const t = useT();
  const [d, setD] = useState<RuleDefinition>(initial);
  const [texts, setTexts] = useState<string[]>(initial.when.all.map((c) => valueText(c.value)));
  const [payers, setPayers] = useState((initial.scope?.payers ?? []).join(", "));
  const [pack, setPack] = useState<Pack>("custom");
  const set = (patch: Partial<RuleDefinition>) => setD((x) => ({ ...x, ...patch }));
  const setCond = (i: number, patch: Partial<Condition>) =>
    setD((x) => ({ ...x, when: { all: x.when.all.map((c, j) => (j === i ? { ...c, ...patch } : c)) } }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const all = d.when.all.map((c, i) => ({ ...c, value: parseValue(c.op, texts[i] ?? "") }));
    const scope = { payers: payers.split(",").map((p) => p.trim().toUpperCase()).filter(Boolean),
                    effective_from: d.scope?.effective_from ?? null, effective_to: d.scope?.effective_to ?? null };
    onSave(cleanDefinition({ ...d, when: { all }, scope }), pack);
  };

  return (
    <form className="rule-editor card" onSubmit={submit} aria-label={isNew ? t("rules.new") : t("rules.edit")}>
      <h2 className="card-title">{isNew ? t("rules.new") : t("rules.edit")}</h2>
      <div className="grid">
        {isNew && (
          <>
            <div className="field">
              <label htmlFor="r-family">{t("rules.family")}</label>
              <select id="r-family" value={d.family} onChange={(e) => {
                const family = e.target.value as RuleDefinition["family"];
                set({ family, id: d.id.replace(/^[A-Z]{2}-/, `${family}-`) });
              }}>
                {FAMILIES.map((f) => <option key={f} value={f}>{f} · {enumLabel(t, "reason.family", f)}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="r-id">{t("rules.id")}</label>
              <input id="r-id" dir="ltr" required value={d.id} onChange={(e) => set({ id: e.target.value.toUpperCase() })} />
            </div>
            <div className="field">
              <label htmlFor="r-pack">{t("rules.pack")}</label>
              <select id="r-pack" value={pack} onChange={(e) => setPack(e.target.value as Pack)}>
                {(["custom", "payer"] as const).map((p) => <option key={p} value={p}>{enumLabel(t, "pack", p)}</option>)}
              </select>
            </div>
          </>
        )}
        <div className="field">
          <label htmlFor="r-action">{t("rules.action")}</label>
          <select id="r-action" value={d.action} onChange={(e) => set({ action: e.target.value as RuleAction })}>
            {meta.actions.map((a) => <option key={a} value={a}>{enumLabel(t, "ruleAction", a)}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="r-code">{t("rules.code")}</label>
          <input id="r-code" dir="ltr" value={d.chi_code ?? ""} placeholder={`${d.family}-1-1`} onChange={(e) => set({ chi_code: e.target.value.toUpperCase() })} />
        </div>
        <div className="field wide">
          <label htmlFor="r-title">{t("rules.titleEn")}</label>
          <input id="r-title" dir="ltr" required value={d.title} onChange={(e) => set({ title: e.target.value })} />
        </div>
        <div className="field wide">
          <label htmlFor="r-title-ar">{t("rules.titleAr")}</label>
          <input id="r-title-ar" dir="rtl" lang="ar" value={d.title_ar ?? ""} onChange={(e) => set({ title_ar: e.target.value })} />
        </div>
      </div>

      <fieldset className="logic">
        <legend>{t("rules.logic")}</legend>
        <p className="muted small">{t("rules.logic.hint")}</p>
        {d.when.all.map((c, i) => (
          <div className="cond-row" key={i}>
            <span className="cond-lead">{i === 0 ? t("rules.if") : t("rules.and")}</span>
            <label className="sr-only" htmlFor={`c-field-${i}`}>{t("rules.field")}</label>
            <select id={`c-field-${i}`} required value={c.field} onChange={(e) => setCond(i, { field: e.target.value })}>
              <option value="">{t("rules.pickField")}</option>
              {meta.fields.map((f) => <option key={f} value={f}>{f}</option>)}
            </select>
            <label className="sr-only" htmlFor={`c-op-${i}`}>{t("rules.op")}</label>
            <select id={`c-op-${i}`} value={c.op} onChange={(e) => setCond(i, { op: e.target.value })}>
              {meta.operators.map((o) => <option key={o} value={o}>{enumLabel(t, "op", o)}</option>)}
            </select>
            {!NO_VALUE_OPS.has(c.op) && (
              <>
                <label className="sr-only" htmlFor={`c-value-${i}`}>{t("rules.value")}</label>
                <input id={`c-value-${i}`} dir="ltr" required value={texts[i] ?? ""}
                  placeholder={LIST_OPS.has(c.op) ? t("rules.value.list") : t("rules.value")}
                  onChange={(e) => setTexts((x) => x.map((v, j) => (j === i ? e.target.value : v)))} />
              </>
            )}
            {d.when.all.length > 1 && (
              <button type="button" className="btn btn-quiet" aria-label={t("rules.removeCond")} onClick={() => {
                setD((x) => ({ ...x, when: { all: x.when.all.filter((_, j) => j !== i) } }));
                setTexts((x) => x.filter((_, j) => j !== i));
              }}>✕</button>
            )}
          </div>
        ))}
        <button type="button" className="link-btn" onClick={() => {
          setD((x) => ({ ...x, when: { all: [...x.when.all, { field: "", op: "eq", value: "" }] } }));
          setTexts((x) => [...x, ""]);
        }}>{t("rules.addCond")}</button>
      </fieldset>

      <div className="grid">
        <div className="field wide">
          <label htmlFor="r-msg">{t("rules.messageEn")}</label>
          <textarea id="r-msg" dir="ltr" rows={2} required value={d.message} onChange={(e) => set({ message: e.target.value })} />
        </div>
        <div className="field wide">
          <label htmlFor="r-msg-ar">{t("rules.messageAr")}</label>
          <textarea id="r-msg-ar" dir="rtl" lang="ar" rows={2} value={d.message_ar ?? ""} onChange={(e) => set({ message_ar: e.target.value })} />
        </div>
        <div className="field wide">
          <label htmlFor="r-payers">{t("rules.scope.payers")}</label>
          <input id="r-payers" dir="ltr" value={payers} placeholder={t("rules.scope.all")} onChange={(e) => setPayers(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="r-from">{t("rules.scope.from")}</label>
          <input id="r-from" type="date" value={d.scope?.effective_from ?? ""}
            onChange={(e) => set({ scope: { ...(d.scope ?? {}), effective_from: e.target.value || null } })} />
        </div>
        <div className="field">
          <label htmlFor="r-to">{t("rules.scope.to")}</label>
          <input id="r-to" type="date" value={d.scope?.effective_to ?? ""}
            onChange={(e) => set({ scope: { ...(d.scope ?? {}), effective_to: e.target.value || null } })} />
        </div>
      </div>
      <p className="muted small">{t("rules.saveNote")}</p>
      <div className="form-actions">
        <button type="submit" className="btn btn-primary" disabled={busy}>{t("rules.saveDraft")}</button>
        <button type="button" className="btn" onClick={onCancel}>{t("rules.cancel")}</button>
      </div>
    </form>
  );
}
