import { render, screen } from "@testing-library/react";
import { LIGHT_LABEL, TrafficLight } from "../components/TrafficLight";
import type { Light } from "../api/client";

describe("TrafficLight", () => {
  it.each(["green", "yellow", "red", "grey"] as Light[])("shows a text label for %s", (light) => {
    render(<TrafficLight light={light} />);
    expect(screen.getByText(LIGHT_LABEL[light])).toBeInTheDocument();
  });

  it("uses distinct labels", () => {
    expect(new Set(Object.values(LIGHT_LABEL)).size).toBe(4);
  });
});
