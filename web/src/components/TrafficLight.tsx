import type { Light } from "../api/client";

export const LIGHT_LABEL: Record<Light, string> = {
  green: "Likely approved",
  yellow: "Needs review",
  red: "Likely cut",
  grey: "Not scored",
};

const GLYPH: Record<Light, string> = { green: "✓", yellow: "!", red: "✕", grey: "?" };

export function TrafficLight({ light }: { light: Light }) {
  return (
    <span className={`light light-${light}`} data-light={light}>
      <span className="light-dot" aria-hidden="true">
        {GLYPH[light]}
      </span>
      <span className="light-text">{LIGHT_LABEL[light]}</span>
    </span>
  );
}
