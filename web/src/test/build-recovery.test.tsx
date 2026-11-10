import { cleanup, screen } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { expectLanding, mountTarget } from "./buildTarget";

// The Denial Recovery build (npm run build:recovery): only Recovery's pages and the consoles its profile publishes.
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("the recovery build", () => {
  it.each(["/", "/prior-auth", "/prior-auth/worklist", "/claims", "/documentation", "/documentation/codes", "/insights",
    "/batches/1", "/upload", "/intelligence"])("has no page at %s: it opens Recovery", async (path) => {
    await expectLanding("recovery", path, "/recovery");
  });

  it.each(["/recovery/report", "/recovery/queue", "/recovery/settings/cards", "/account"])("keeps %s", async (path) => {
    await expectLanding("recovery", path, path);
  });

  it.each(["/admin/rules", "/admin/names", "/admin/samples", "/admin/model", "/admin/demos"])(
    "has no other service's admin page at %s", async (path) => {
      await expectLanding("recovery", path, "/admin");
    });

  it("keeps the admin pages its profile publishes, and the owner console without the demo keys", async () => {
    await expectLanding("recovery", "/admin/payers", "/admin/payers");
    cleanup();
    await expectLanding("recovery", "/owner/demos", "/owner");
    expect(screen.queryByRole("link", { name: "Demo keys" })).toBeNull();
  });

  it("names its one service in the header, with no switcher", async () => {
    await mountTarget("recovery", "/recovery/report");
    const name = await screen.findByTestId("service-name");
    expect(name).toHaveTextContent("Denial Recovery");
    expect(name.querySelectorAll("a")).toHaveLength(1);
    expect(screen.queryByTestId("service-tabs")).toBeNull();
  });
});
