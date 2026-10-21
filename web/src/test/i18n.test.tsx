import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, vi } from "vitest";
import { en } from "../i18n/en";
import { ar } from "../i18n/ar";
import { LanguageProvider, STORAGE_KEY, detectLang, makeTranslator } from "../i18n";
import { LanguageToggle } from "../components/LanguageToggle";

describe("dictionaries", () => {
  it("have identical key sets", () => {
    expect(Object.keys(ar).sort()).toEqual(Object.keys(en).sort());
  });

  it("have no empty values and matching placeholders", () => {
    const ph = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort().join(",");
    for (const k of Object.keys(en) as (keyof typeof en)[]) {
      expect(ar[k].trim(), k).not.toBe("");
      expect(ph(ar[k]), k).toBe(ph(en[k]));
    }
  });

  it("interpolates and isolates values in Arabic", () => {
    expect(makeTranslator("en")("upload.rows", { done: 1, total: 2 })).toBe("1 of 2 rows");
    expect(makeTranslator("ar")("upload.rows", { done: 1, total: 2 })).toContain("⁨1⁩");
  });
});

describe("LanguageToggle", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute("dir");
    document.documentElement.lang = "";
  });
  afterEach(() => vi.restoreAllMocks());

  const setup = () => render(<LanguageProvider><LanguageToggle /></LanguageProvider>);

  it("defaults from navigator.language", () => {
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["ar-EG"]);
    expect(detectLang()).toBe("ar");
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["en-US"]);
    expect(detectLang()).toBe("en");
  });

  it("sets lang/dir on change and persists the choice", async () => {
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["en-US"]);
    setup();
    expect(document.documentElement.lang).toBe("en");
    expect(document.documentElement.dir).toBe("ltr");

    await userEvent.click(screen.getByRole("button", { name: /Switch language/ }));
    expect(document.documentElement.lang).toBe("ar");
    expect(document.documentElement.dir).toBe("rtl");
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe("ar");

    await userEvent.click(screen.getByRole("button"));
    expect(document.documentElement.lang).toBe("en");
    expect(document.documentElement.dir).toBe("ltr");
  });

  it("restores the stored language", () => {
    window.localStorage.setItem(STORAGE_KEY, "ar");
    setup();
    expect(document.documentElement.dir).toBe("rtl");
  });

  it("still works when localStorage throws", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["en-US"]);
    setup();
    await userEvent.click(screen.getByRole("button"));
    expect(document.documentElement.dir).toBe("rtl");
  });
});
