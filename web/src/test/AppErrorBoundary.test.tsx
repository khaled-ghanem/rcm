import { lazy, Suspense, type ReactNode } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { AppErrorBoundary } from "../app/components/AppErrorBoundary";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";

const signOut = vi.fn();
function mount(children: ReactNode) {
  return render(<MemoryRouter><LanguageProvider><AuthContext.Provider value={{
    token: "review-session", me: { user: "review", role: "viewer", tenant_id: "review" }, status: "ready",
    ended: null, error: null, signIn: async () => {}, signInDemo: async () => {}, signOut,
  }}><Routes><Route path="/" element={<AppErrorBoundary>{children}</AppErrorBoundary>} />
    <Route path="/login" element={<h1>Sign in again</h1>} /></Routes></AuthContext.Provider></LanguageProvider></MemoryRouter>);
}
afterEach(() => { vi.restoreAllMocks(); signOut.mockClear(); });

it("shows a recovery screen when the signed-in module cannot load", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const Missing = lazy(() => Promise.reject(new TypeError("Failed to fetch dynamically imported module")));
  mount(<Suspense fallback={<p>Loading</p>}><Missing /></Suspense>);
  expect(await screen.findByRole("alert")).toHaveTextContent("This page could not open");
  await waitFor(() => expect(screen.getByRole("heading", { name: "This page could not open" })).toHaveFocus());
  expect(screen.getByRole("button", { name: "Reload page" })).toBeInTheDocument();
  expect(screen.queryByText(/TypeError/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Return to sign-in" }));
  expect(signOut).toHaveBeenCalledOnce();
  expect(await screen.findByRole("heading", { name: "Sign in again" })).toBeInTheDocument();
});

it("keeps the normal signed-in content when there is no error", () => {
  mount(<h1>Workspace loaded</h1>);
  expect(screen.getByRole("heading", { name: "Workspace loaded" })).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
});
