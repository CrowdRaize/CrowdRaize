import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens, type Handler } from "@/test/utils";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

const signedIn = (permissions = ["monitoring"]) => ({ "POST /auth/token/refresh": { body: tokens(me({ role: "admin", admin: { is_super_admin: false, permissions, mfa_enrolled: true } })) } });
const doc = (over: Record<string, unknown> = {}) => ({ id: "k1", title: "SAFE basics", source: "CrowdRaise curated summary", topic: "legal_us", status: "indexed", failure_code: null, chunk_count: 5, curated: true, created_by: null, created_at: "2026-12-01T10:00:00Z", indexed_at: "2026-12-01T10:01:00Z", ...over });
const base = (over: Record<string, Handler> = {}): Record<string, Handler> => ({ ...signedIn(), "GET /admin/kb/documents": { body: { results: [doc()], next_cursor: null } }, ...over });
const upload: Record<string, Handler> = {
  "POST /files/presign": { status: 201, body: { document_id: "d1", upload_url: "http://localhost:9000/bucket", fields: { key: "abc" }, expires_at: "2026-12-01T10:00:00Z" } },
  "POST /bucket": { status: 204 },
  "POST /files/d1/complete": { body: { id: "d1", scan_status: "pending" } },
  "GET /files/d1": { body: { id: "d1", scan_status: "clean" } },
};

async function fillForm(file = new File(["# Hiring"], "hiring.md", { type: "" })) {
  const u = userEvent.setup({ applyAccept: false });
  await u.click(await screen.findByRole("button", { name: "Add document" }));
  await u.upload(screen.getByLabelText("File"), file);
  await u.type(screen.getByLabelText("Title"), "Hiring first engineers");
  await u.type(screen.getByLabelText("Source"), "Team note");
  await u.selectOptions(screen.getByLabelText("Topic"), "other");
  await u.type(screen.getByLabelText("Reason"), "Founders ask often");
  await u.click(screen.getByRole("button", { name: "Add document" }));
  return u;
}

describe("knowledge base", () => {
  it("needs the monitoring permission", async () => {
    const api = mockApi(signedIn(["kyc"]));
    renderApp("/admin/kb");
    expect(await screen.findByText(/monitoring permission required/i)).toBeInTheDocument();
    expect(api.find("GET", "/admin/kb/documents")).toHaveLength(0);
  });

  it("lists documents with their state and filters on the server", async () => {
    const api = mockApi(base({ "GET /admin/kb/documents": { body: { results: [doc(), doc({ id: "k2", title: "Scan", status: "failed", failure_code: "empty_text", curated: false, created_by: { id: "a", full_name: "Ada Admin" } })], next_cursor: null } } }));
    renderApp("/admin/kb");
    expect(await screen.findByText(/5 sections/)).toBeInTheDocument();
    expect(screen.getByText(/too little text/i)).toBeInTheDocument();
    expect(screen.getByText(/added by ada admin/i)).toBeInTheDocument();
    const u = userEvent.setup();
    await u.selectOptions(screen.getByLabelText("Show status"), "failed");
    await u.selectOptions(screen.getByLabelText("Show topic"), "legal_us");
    await waitFor(() => {
      const last = api.find("GET", "/admin/kb/documents").at(-1)!.search;
      expect([last.get("status"), last.get("topic")]).toEqual(["failed", "legal_us"]);
    });
  });

  it("uploads, waits for the scan and adds a Markdown file the browser has no type for", async () => {
    const api = mockApi(base({ ...upload, "POST /admin/kb/documents": { status: 201, body: doc({ id: "k9", status: "pending" }) } }));
    renderApp("/admin/kb");
    await fillForm();
    expect(await screen.findByText(/was added/i)).toBeInTheDocument();
    expect(api.find("POST", "/files/presign")[0]!.body).toEqual({ kind: "kb_source", filename: "hiring.md", size: 8, mime: "text/markdown" });
    expect(api.find("GET", "/files/d1")).toHaveLength(1);
    expect(api.find("POST", "/admin/kb/documents")[0]!.body).toEqual({ document_id: "d1", title: "Hiring first engineers", source: "Team note", topic: "other", reason: "Founders ask often" });
  });

  it("does not upload the file again when adding is retried", async () => {
    let tries = 0;
    const api = mockApi(base({ ...upload, "POST /admin/kb/documents": () => (++tries === 1 ? err(400, "validation_error", "Invalid input.", { fields: { reason: ["Leave out email addresses."] } }) : { status: 201, body: doc() }) }));
    renderApp("/admin/kb");
    const u = await fillForm();
    expect(await screen.findByText("Leave out email addresses.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Add document" }));
    expect(await screen.findByText(/was added/i)).toBeInTheDocument();
    expect(api.find("POST", "/files/presign")).toHaveLength(1);
  });

  it("refuses a wrong file type and missing fields before any upload", async () => {
    const api = mockApi(base());
    renderApp("/admin/kb");
    const u = await fillForm(new File(["x"], "photo.png", { type: "image/png" }));
    expect(await screen.findByText(/use a pdf, word/i)).toBeInTheDocument();
    await u.clear(screen.getByLabelText("Title"));
    await u.click(screen.getByRole("button", { name: "Add document" }));
    expect(screen.getByText(/enter a title/i)).toBeInTheDocument();
    expect(api.find("POST", "/files/presign")).toHaveLength(0);
  });

  it("removes a document with a reason", async () => {
    let removed = false;
    const api = mockApi(
      base({
        "GET /admin/kb/documents": () => ({ body: { results: removed ? [] : [doc()], next_cursor: null } }),
        "DELETE /admin/kb/documents/k1": () => {
          removed = true;
          return { status: 204 };
        },
      }),
    );
    renderApp("/admin/kb");
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Remove SAFE basics" }));
    const confirm = screen.getByRole("button", { name: "Remove document" });
    expect(confirm).toBeDisabled();
    await u.type(screen.getByLabelText("Reason for removing"), "Out of date");
    await u.click(confirm);
    expect(await screen.findByText(/was removed/i)).toBeInTheDocument();
    expect(await screen.findByText(/no documents yet/i)).toBeInTheDocument();
    expect(api.find("DELETE", "/admin/kb/documents/k1")[0]!.body).toEqual({ reason: "Out of date" });
  });

  it("keeps the document and explains when the knowledge store is down", async () => {
    mockApi(base({ "DELETE /admin/kb/documents/k1": err(503, "provider_unavailable", "The knowledge store is temporarily unavailable. Try again shortly.") }));
    renderApp("/admin/kb");
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Remove SAFE basics" }));
    await u.type(screen.getByLabelText("Reason for removing"), "Out of date");
    await u.click(screen.getByRole("button", { name: "Remove document" }));
    expect(await screen.findByText(/knowledge store is temporarily unavailable/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "SAFE basics" })).toBeInTheDocument();
  });
});
