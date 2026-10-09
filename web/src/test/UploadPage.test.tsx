import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, vi } from "vitest";
import { AuthContext } from "../auth";
import { UploadPage } from "../pages/UploadPage";

const auth = {
  token: "tok",
  me: { user: "dev", role: "admin", tenant_id: "demo" },
  status: "ready" as const,
  error: null,
  setToken: () => {},
};

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function setup() {
  return render(
    <AuthContext.Provider value={auth}>
      <UploadPage pollMs={10} />
    </AuthContext.Provider>,
  );
}

const file = () => new File(["a,b"], "claims.csv", { type: "text/csv" });

afterEach(() => vi.unstubAllGlobals());

describe("UploadPage", () => {
  it("uploads, polls until done, then offers the download", async () => {
    const statuses = ["running", "done"];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/v1/batches") && init?.method === "POST") return json(202, { batch_id: "b1", status: "queued" });
      const status = statuses.shift() ?? "done";
      return json(200, { batch_id: "b1", status, rows_total: 10, rows_done: status === "done" ? 10 : 4, error: null, filename: "claims.csv" });
    });
    vi.stubGlobal("fetch", fetchMock);
    setup();

    await userEvent.upload(screen.getByTestId("file-input"), file());
    expect(await screen.findByRole("button", { name: "Download result" })).toBeInTheDocument();
    const call = fetchMock.mock.calls[0];
    expect((call[1]!.headers as Headers).get("Authorization")).toBe("Bearer tok");
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(3);
  });

  it("shows the server error when the upload is rejected", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(413, { error: { code: "payload_too_large", message: "File is larger than 50 MB" } })));
    setup();
    await userEvent.upload(screen.getByTestId("file-input"), file());
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("File is larger than 50 MB"));
    expect(screen.queryByRole("button", { name: "Download result" })).not.toBeInTheDocument();
  });

  it("shows the failure message when the batch fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? json(202, { batch_id: "b2", status: "queued" })
        : json(200, { batch_id: "b2", status: "failed", rows_total: null, rows_done: null, error: "Missing column: payer", filename: "claims.csv" })));
    setup();
    await userEvent.upload(screen.getByTestId("file-input"), file());
    expect(await screen.findByRole("alert")).toHaveTextContent("Missing column: payer");
  });
});
