import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { useVisitBeacon, visitOf } from "../site/visits";

afterEach(() => { vi.unstubAllGlobals(); });

function Counted() {
  useVisitBeacon();
  return null;
}

describe("the site's page views", () => {
  it("say only the page and where the visitor came from", () => {
    expect(visitOf("/services/recovery", "?utm_source=linkedin&utm_medium=post", "", "teriaq.example"))
      .toEqual({ path: "/services/recovery", source: "linkedin" });
    expect(visitOf("/", "", "https://www.google.com/search?q=teriaq", "teriaq.example")).toEqual({ path: "/", source: "www.google.com" });
    expect(visitOf("/book", "", "https://teriaq.example/", "teriaq.example")).toEqual({ path: "/book", source: null }); // from the site itself
    expect(visitOf("/book", "", "not a url", "teriaq.example")).toEqual({ path: "/book", source: null });
  });

  it("are sent as a beacon, and not at all when the browser asks not to be tracked", () => {
    const beacon = vi.fn(() => true);
    vi.stubGlobal("navigator", { ...navigator, sendBeacon: beacon, doNotTrack: "0" });
    render(<MemoryRouter initialEntries={["/services/claims"]}><Counted /></MemoryRouter>);
    expect(beacon).toHaveBeenCalledTimes(1);
    expect((beacon.mock.calls[0] as unknown[])[0]).toBe("/v1/site/visit");
    vi.stubGlobal("navigator", { ...navigator, sendBeacon: beacon, doNotTrack: "1" });
    render(<MemoryRouter initialEntries={["/book"]}><Counted /></MemoryRouter>);
    expect(beacon).toHaveBeenCalledTimes(1);
  });
});
