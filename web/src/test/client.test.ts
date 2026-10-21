import { vi } from "vitest";
import { ApiError, errorMessage, parseError, score, uploadBatch } from "../api/client";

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
