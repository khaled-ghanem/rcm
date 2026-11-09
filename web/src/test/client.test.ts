import { vi } from "vitest";
import { ApiError, errorMessage, getMe, parseError, refreshSession, score, setRefreshable, setRefreshedHandler, setUnauthorizedHandler, signOutServer, uploadBatch } from "../shared/api/client";
import { makeTranslator } from "../shared/i18n";

const res = (status: number, body: unknown) =>
  new Response(typeof body === "string" ? body : JSON.stringify(body), { status });

describe("parseError", () => {
  it("parses the {error:{code,message}} shape", async () => {
    const e = await parseError(res(403, { error: { code: "forbidden", message: "Tenant mismatch", details: [] } }));
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(403);
    expect(e.code).toBe("forbidden");
    expect(e.message).toBe("Tenant mismatch");
  });

  it("flattens FastAPI validation details", async () => {
    const e = await parseError(res(422, { detail: [{ loc: ["body", "lines", 0, "amount"], msg: "bad", type: "x" }] }));
    expect(e.code).toBe("validation_error");
    expect(e.message).toContain("lines.0.amount: bad");
  });

  it("falls back for non-JSON bodies", async () => {
    const e = await parseError(res(502, "<html>bad gateway</html>"));
    expect(e.code).toBe("http_error");
    expect(e.message).toContain("502");
  });

  it("formats messages with the code", () => {
    expect(errorMessage(new ApiError(409, "not_ready", "The result is not ready"))).toBe("The result is not ready (not_ready)");
  });
});

describe("lang query parameter", () => {
  afterEach(() => vi.unstubAllGlobals());
  const ok = () => new Response(JSON.stringify({ batch_id: "b", status: "queued", lines: [] }), { status: 200 });

  it("appends ?lang= to POST /v1/score", async () => {
    const f = vi.fn(async () => ok());
    vi.stubGlobal("fetch", f);
    await score("tok", { tenant_id: "demo", lines: [] }, "ar");
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toContain("/v1/score?lang=ar");
    expect(init.method).toBe("POST");
    await score("tok", { tenant_id: "demo", lines: [] }, "en");
    expect((f.mock.calls[1] as unknown as [string])[0]).toContain("/v1/score?lang=en");
  });

  it("appends ?lang= to POST /v1/batches", async () => {
    const f = vi.fn(async () => ok());
    vi.stubGlobal("fetch", f);
    await uploadBatch("tok", new File(["x"], "a.csv"), "ar");
    expect((f.mock.calls[0] as unknown as [string])[0]).toContain("/v1/batches?lang=ar");
  });
});


describe("errorMessage in Arabic", () => {
  const ar = makeTranslator("ar");
  const hasLatinWords = (text: string) => /[A-Za-z]{3,}/.test(text);

  it("says known server errors in Arabic, without the English text or the code", () => {
    for (const [code, message] of [["not_ready", "The result is not ready"], ["forbidden", "Requires role admin"], ["rate_limited", "Too many requests"],
                                    ["not_found", "Batch not found"], ["unauthorized", "Invalid or expired token"]]) {
      const text = errorMessage(new ApiError(400, code, message), ar);
      expect(hasLatinWords(text)).toBe(false);
      expect(text).not.toContain("(");
    }
  });

  it("says upload problems in Arabic, including the list of missing columns", () => {
    const text = errorMessage(new ApiError(422, "bad_upload", "Missing required columns: ['ServiceCode', 'RequestAmount']"), ar);
    expect(text).toContain("ServiceCode, RequestAmount");
    expect(text).toContain("ينقصه");
    expect(errorMessage(new Error("The file is empty."), ar)).toBe("الملف فارغ.");
    expect(errorMessage(new Error("The file has more than 500000 rows."), ar)).toBe("عدد صفوف الملف أكبر من المسموح.");
  });

  it("keeps the server wording (with the code) for English and for callers without a translator", () => {
    expect(errorMessage(new ApiError(409, "not_ready", "The result is not ready"))).toBe("The result is not ready (not_ready)");
    expect(errorMessage(new ApiError(409, "not_ready", "The result is not ready"), makeTranslator("en"))).toBe("The result is not ready (not_ready)");
  });

  it("falls back to the server text for a code it does not know", () => {
    expect(errorMessage(new ApiError(418, "teapot", "I am a teapot"), ar)).toBe("I am a teapot (teapot)");
  });
});

describe("staying signed in", () => {
  afterEach(() => {
    setRefreshable(null);
    setUnauthorizedHandler(null);
    setRefreshedHandler(null);
    vi.unstubAllGlobals();
  });

  const SESSION = { access_token: "fresh", token_type: "bearer", expires_in: 43200, role: "operator", console: "app" };

  it("renews an ended session once from the refresh cookie and retries with the new one", async () => {
    const seen: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      const auth = new Headers(init?.headers).get("Authorization") ?? "";
      seen.push(`${init?.method ?? "GET"} ${url} ${auth}`);
      if (url === "/v1/auth/refresh") {
        expect(init?.credentials).toBe("include");
        return res(200, SESSION);
      }
      return auth === "Bearer fresh" ? res(200, { user: "u" }) : res(401, { error: { code: "unauthorized", message: "x" } });
    }));
    const renewed = vi.fn();
    const ended = vi.fn();
    setRefreshedHandler(renewed);
    setUnauthorizedHandler(ended);
    setRefreshable("stale");
    const [a, b] = await Promise.all([getMe("stale"), getMe("stale")]);
    expect(a).toEqual({ user: "u" });
    expect(b).toEqual({ user: "u" });
    expect(seen.filter((s) => s.startsWith("POST /v1/auth/refresh"))).toHaveLength(1);  // one renewal for both calls
    expect(renewed).toHaveBeenCalledWith(SESSION);
    expect(ended).not.toHaveBeenCalled();
    await getMe("stale");  // a component still holding the old one goes straight to the new one
    expect(seen[seen.length - 1]).toBe("GET /v1/me Bearer fresh");
  });

  it("asks to sign in again when the cookie opens nothing, and never renews a session it was not told about", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      url === "/v1/auth/refresh" ? res(401, { error: { code: "session_ended", message: "x" } }) : res(401, { error: { code: "unauthorized", message: "x" } })));
    const ended = vi.fn();
    setUnauthorizedHandler(ended);
    setRefreshable("mine");
    await expect(getMe("mine")).rejects.toBeInstanceOf(ApiError);
    expect(ended).toHaveBeenCalledTimes(1);
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockClear();
    await expect(getMe("support-tab")).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock.mock.calls.map((c) => c[0])).toEqual(["/v1/me"]);  // no refresh for a support tab
  });

  it("asks the server to end the cookie on sign-out", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    await signOutServer();
    expect(fetchMock).toHaveBeenCalledWith("/v1/auth/logout", { method: "POST", credentials: "include" });
    expect(await refreshSession().then(() => "done")).toBe("done");
  });
});
