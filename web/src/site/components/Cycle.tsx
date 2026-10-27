import { Icon } from "../../shared/components/Icon";
import { useT, type MsgKey } from "../../shared/i18n";

const PREVENT: MsgKey[] = ["cycle.step.pa", "cycle.step.coding", "cycle.step.claim"];
const RECOVER: MsgKey[] = ["cycle.step.answer", "cycle.step.resubmit"];

/**
 * The hero's picture: the revenue cycle in two halves, what Teriaq does before a request is sent ("prevent") and after
 * the payer answers ("recover"), and the loop that turns every pattern of denial into a rule.
 */
export function CycleVisual() {
  const t = useT();
  const half = (kind: "prevent" | "recover", steps: MsgKey[]) => (
    <div className={`cycle-half is-${kind}`}>
      <p className="cycle-head">
        <span className="cycle-mark"><Icon name={kind === "prevent" ? "shield" : "recover"} size={18} /></span>
        <b>{t(`offer.${kind}.name`)}</b>
        <span className="cycle-when">{t(kind === "prevent" ? "cycle.before" : "cycle.after")}</span>
      </p>
      <ol className="cycle-steps">
        {steps.map((s) => <li key={s}>{t(s)}</li>)}
      </ol>
    </div>
  );
  return (
    <div className="cycle" role="group" aria-label={t("cycle.label")}>
      {half("prevent", PREVENT)}
      {half("recover", RECOVER)}
      <p className="cycle-loop"><Icon name="rule" size={18} />{t("cycle.loop")}</p>
    </div>
  );
}
