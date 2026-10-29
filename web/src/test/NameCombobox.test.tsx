import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { DEBOUNCE_MS, NameCombobox } from "../app/components/NameCombobox";
import type { ReferenceOption } from "../shared/api/client";

const auth = { token: "tok", me: { user: "u", role: "operator", tenant_id: "demo" }, status: "ready" as const, error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {} };

function Harness({ onSelect }: { onSelect?: (o: ReferenceOption) => void }) {
  const [value, setValue] = useState("");
  return (
    <AuthContext.Provider value={auth}>
      <LanguageProvider>
        <label htmlFor="p">Payer</label>
        <NameCombobox id="p" field="payer" value={value} onChange={setValue} onSelect={onSelect} />
      </LanguageProvider>
    </AuthContext.Provider>
  );
}

const reply = (options: unknown[]) => new Response(JSON.stringify({ field: "payer", options }), { status: 200 });

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("NameCombobox", () => {
  it("looks up once after the debounce, not on every keystroke", async () => {
    const fetchMock = vi.fn(async (_url: string) => reply([{ value: "BUPA ARABIA" }]));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<Harness />);
    await user.type(screen.getByRole("combobox"), "bup");
    expect(fetchMock).not.toHaveBeenCalled();
    await act(async () => { vi.advanceTimersByTime(DEBOUNCE_MS + 10); });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(String(fetchMock.mock.calls[0][0])).toContain("q=bup");
    expect(await screen.findByRole("option", { name: /BUPA ARABIA/ })).toBeInTheDocument();
  });

  it("works with the keyboard: arrows move, Enter picks, Escape closes", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply([{ value: "BUPA ARABIA" }, { value: "BUPA GULF" }])));
    const picked: string[] = [];
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<Harness onSelect={(o) => picked.push(o.value)} />);
    const box = screen.getByRole("combobox");
    await user.type(box, "bup");
    await act(async () => { vi.advanceTimersByTime(DEBOUNCE_MS + 10); });
    await screen.findAllByRole("option");
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(box).toHaveAttribute("aria-activedescendant", expect.stringContaining("opt-1"));
    await user.keyboard("{Enter}");
    expect(box).toHaveValue("BUPA GULF");
    expect(picked).toEqual(["BUPA GULF"]);
    expect(box).toHaveAttribute("aria-expanded", "false");
  });

  it("Escape closes the list without changing the text", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply([{ value: "BUPA ARABIA" }])));
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<Harness />);
    const box = screen.getByRole("combobox");
    await user.type(box, "bup");
    await act(async () => { vi.advanceTimersByTime(DEBOUNCE_MS + 10); });
    await screen.findByRole("option");
    await user.keyboard("{Escape}");
    expect(box).toHaveAttribute("aria-expanded", "false");
    expect(box).toHaveValue("bup");
  });

  it("free text is allowed and gets the not-in-the-list hint", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply([{ value: "BUPA ARABIA" }])));
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<Harness />);
    await user.type(screen.getByRole("combobox"), "my own payer");
    await act(async () => { vi.advanceTimersByTime(DEBOUNCE_MS + 10); });
    expect(await screen.findByText(/Not in the known list/)).toBeInTheDocument();
  });

  it("no hint when the text is exactly a known name", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply([{ value: "BUPA ARABIA" }])));
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<Harness />);
    await user.type(screen.getByRole("combobox"), "BUPA ARABIA");
    await act(async () => { vi.advanceTimersByTime(DEBOUNCE_MS + 10); });
    await screen.findByRole("option");
    expect(screen.queryByText(/Not in the known list/)).toBeNull();
  });

  it("silently behaves as a plain input when the endpoint fails, and stops asking", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ error: { code: "no_reference", message: "x" } }), { status: 409 }));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<Harness />);
    const box = screen.getByRole("combobox");
    await user.type(box, "abc");
    await act(async () => { vi.advanceTimersByTime(DEBOUNCE_MS + 10); });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    await user.type(box, "d");
    await act(async () => { vi.advanceTimersByTime(DEBOUNCE_MS + 10); });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(box).toHaveValue("abcd");
    expect(screen.queryByRole("option")).toBeNull();
    expect(screen.queryByText(/Not in the known list/)).toBeNull();
  });

  it("makes no request until the user interacts", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<Harness />);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
