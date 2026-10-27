import { render, screen } from "@testing-library/react";
import { TrafficLight } from "../app/components/TrafficLight";
import { LanguageProvider, DICTS } from "../shared/i18n";
import type { Light } from "../shared/api/client";

const LIGHTS: Light[] = ["green", "yellow", "red", "grey"];

describe("TrafficLight", () => {
  it.each(LIGHTS)("shows a text label for %s", (light) => {
    render(<TrafficLight light={light} />);
    expect(screen.getByText(DICTS.en[`light.${light}`])).toBeInTheDocument();
  });

  it("uses distinct labels in each language", () => {
    for (const lang of ["en", "ar"] as const) {
      expect(new Set(LIGHTS.map((l) => DICTS[lang][`light.${l}`])).size).toBe(4);
    }
  });

  it("renders Arabic labels under the Arabic provider", () => {
    window.localStorage.setItem("rcm.lang", "ar");
    render(<LanguageProvider><TrafficLight light="red" /></LanguageProvider>);
    expect(screen.getByText(DICTS.ar["light.red"])).toBeInTheDocument();
    window.localStorage.clear();
  });
});
