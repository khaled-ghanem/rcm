import { cleanup, screen } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { expectLanding, mountTarget } from "./buildTarget";

// The Denial Insights build (npm run build:insights): only the intelligence page and the consoles its profile publishes.
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("the insights build", () => {
  it.each(["/", "/recovery", "/recovery/queue", "/recovery/report", "/recovery/settings/cards", "/prior-auth", "/claims",
    "/documentation", "/batches/1", "/upload", "/ask/a-doctor-link"])("has no page at %s: it opens Insights", async (path) => {
    await expectLanding("insights", path, "/insights");
  });

  it.each(["/intelligence"])("keeps the old address %s", async (path) => {
    await expectLanding("insights", path, "/insights");
  });

  it.each(["/admin/payers", "/admin/rules", "/admin/names", "/admin/samples", "/admin/model", "/admin/demos"])(
    "has no other service's admin page at %s", async (path) => {
      await expectLanding("insights", path, "/admin");
    });

  it("keeps the shared admin pages and the owner console without the demo keys", async () => {
    await expectLanding("insights", "/admin/users", "/admin/users");
    cleanup();
    await expectLanding("insights", "/owner/demos", "/owner");
  });

  it("names its one service in the header, with no switcher", async () => {
    await mountTarget("insights", "/insights");
    expect(await screen.findByTestId("service-name")).toHaveTextContent("Denial Insights");
    expect(screen.queryByTestId("service-tabs")).toBeNull();
  });
});
