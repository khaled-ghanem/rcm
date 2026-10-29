import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me } from "../shared/api/client";
import { AuthContext, type AuthState } from "../app/auth";
import { BranchNote, BranchProvider, BranchSwitcher } from "../app/components/Branch";
import { getQueue } from "../shared/api/claims";
import { currentBranch, setCurrentBranch } from "../shared/api/branchState";
import { LanguageProvider } from "../shared/i18n";

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
afterEach(() => { vi.unstubAllGlobals(); setCurrentBranch(null); window.localStorage.clear(); });

function auth(me: Partial<Me>): AuthState {
  return { token: "tok", me: { user: "sam", role: "operator", tenant_id: "h1", ...me }, status: "ready", ended: null, error: null,
    signIn: async () => {}, signInDemo: async () => {}, signOut: () => {} };
}

function mount(sites: { all: boolean; sites: { id: number; name: string; city: string }[] }) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    calls.push(url);
    return url === "/v1/me/sites" ? json(sites) : json({ claims: [], total: 0, at_stake: 0, payers: [] });
  }));
  render(
    <MemoryRouter><AuthContext.Provider value={auth({})}><LanguageProvider>
      <BranchProvider><BranchSwitcher /><BranchNote /></BranchProvider>
    </LanguageProvider></AuthContext.Provider></MemoryRouter>,
  );
  return calls;
}

const TWO = [{ id: 1, name: "North", city: "Doha" }, { id: 2, name: "South", city: "Wakra" }];

describe("the branch the workspace shows", () => {
  it("lets a person who sees several branches pick one, and the lists follow it", async () => {
    const calls = mount({ all: true, sites: TWO });
    const [pick] = await screen.findAllByRole("combobox", { name: "Branch" });  // the header's (the note has one too)
    expect(screen.getByText(/belong to the whole hospital/)).toBeInTheDocument();
    await userEvent.selectOptions(pick, "2");
    expect(currentBranch()).toBe(2);
    expect(window.localStorage.getItem("rcm.branch.h1")).toBe("2");
    expect(screen.getByText(/belong to the South branch/)).toBeInTheDocument();
    await getQueue("tok", { limit: 5 });
    expect(calls[calls.length - 1]).toBe("/v1/recovery/queue?limit=5&site=2");
  });

  it("asks someone limited to several branches to choose before uploading", async () => {
    mount({ all: false, sites: TWO });
    expect((await screen.findAllByRole("option", { name: "All my branches" })).length).toBeGreaterThan(0);
    expect(screen.getByRole("status")).toHaveTextContent(/choose which one these files belong to/);
  });

  it("gives a one-branch person their branch, without a choice", async () => {
    mount({ all: false, sites: [TWO[0]] });
    expect(await screen.findByText("North")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
    await waitFor(() => expect(currentBranch()).toBe(1));
  });
});
