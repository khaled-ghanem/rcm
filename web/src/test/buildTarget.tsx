import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { vi } from "vitest";

/*
 * Mounts the platform as one build sees it (shared/target.ts): VITE_TARGET is set before the modules load, as the
 * build's constant would be, and every service is subscribed, so only the build can hide a page.
 */

const ALL = ["recovery", "prior_auth", "claims", "documentation", "insights"];
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>;
}

export async function mountTarget(target: string, path: string) {
  vi.resetModules();
  vi.stubEnv("VITE_TARGET", target);
  vi.stubGlobal("fetch", vi.fn(async () => json({ error: { code: "not_found", message: "x" } }, 404)));
  const { default: App } = await import("../app/App");
  const { AuthContext } = await import("../app/auth");
  const { LanguageProvider } = await import("../shared/i18n");
  const value = {
    token: "tok", status: "ready" as const, ended: null, error: null,
    me: { user: "sara", name: "Sara", role: "admin" as const, tenant_id: "h1", console: "admin" as const, platform_owner: true, products: ALL },
    signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
  };
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthContext.Provider value={value}><LanguageProvider><App /><Where /></LanguageProvider></AuthContext.Provider>
    </MemoryRouter>,
  );
}

/** The build leaves someone who opens `path` on `expected`, once its redirects and lazy routes have settled. */
export async function expectLanding(target: string, path: string, expected: string) {
  await mountTarget(target, path);
  await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(new RegExp(`^${expected}$`)));
  await waitFor(() => expect(document.querySelector("#main, .console-shell")).not.toBeNull());
  expect(screen.getByTestId("where")).toHaveTextContent(new RegExp(`^${expected}$`));
}
