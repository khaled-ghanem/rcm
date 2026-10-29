import type { Light } from "../../shared/api/client";
import { useT } from "../../shared/i18n";

const GLYPH: Record<Light, string> = { green: "✓", yellow: "!", red: "✕", grey: "?" };

export function TrafficLight({ light }: { light: Light }) {
  const t = useT();
  return (
    <span className={`light light-${light}`} data-light={light}>
      <span className="light-dot" aria-hidden="true">
        {GLYPH[light]}
      </span>
      <span className="light-text">{t(`light.${light}`)}</span>
    </span>
  );
}
