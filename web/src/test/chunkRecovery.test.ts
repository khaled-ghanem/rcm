import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installChunkRecovery } from "../app/chunkRecovery";

const loadFailure = (message = "Failed to fetch dynamically imported module: /app/assets/old.js") => {
  const event = new Event("vite:preloadError", { cancelable: true });
  Object.assign(event, { payload: new TypeError(message) });
  window.dispatchEvent(event);
  return event;
};

let remove: (() => void) | undefined;
beforeEach(() => window.sessionStorage.clear());
afterEach(() => { remove?.(); vi.restoreAllMocks(); window.sessionStorage.clear(); });

describe("recovering a cached sign-in page's missing module", () => {
  it("refreshes once while preserving the session and allows a later release to recover", () => {
    let now = 100_000;
    vi.spyOn(Date, "now").mockImplementation(() => now);
    window.sessionStorage.setItem("rcm.support", "kept-session");
    const reload = vi.fn();
    remove = installChunkRecovery(reload);
    loadFailure();
    expect(reload).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem("rcm.support")).toBe("kept-session");
    expect(loadFailure().defaultPrevented).toBe(false);
    expect(reload).toHaveBeenCalledTimes(1);
    now += 60_001;
    loadFailure("Unable to preload CSS for /app/assets/old.css");
    expect(reload).toHaveBeenCalledTimes(2);
  });

  it("leaves repeated, offline, and unrelated errors for the visible error boundary", () => {
    const reload = vi.fn();
    remove = installChunkRecovery(reload);
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    expect(loadFailure().defaultPrevented).toBe(false);
    expect(reload).not.toHaveBeenCalled();
    vi.restoreAllMocks();
    expect(loadFailure("Cannot read properties of undefined").defaultPrevented).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });

  it("does not risk a refresh loop when browser storage is unavailable", () => {
    const reload = vi.fn();
    remove = installChunkRecovery(reload);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Storage blocked"); });
    expect(loadFailure().defaultPrevented).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });
});
