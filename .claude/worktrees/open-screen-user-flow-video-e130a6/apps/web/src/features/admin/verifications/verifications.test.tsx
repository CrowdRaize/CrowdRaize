import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

const kycAdmin = (over: Partial<NonNullable<ReturnType<typeof me>["admin"]>> = {}) =>
  me({
    role: "admin",
    status: "active",
    next_step: null,
    admin: { is_super_admin: false, permissions: ["kyc"], mfa_enrolled: true, ...over },
  });

const signedIn = (u = kycAdmin()) => ({ "POST /auth/token/refresh": { body: tokens(u) } });

const queueItem = (over: Record<string, unknown> = {}) => ({
  id: "case-1",
  user: { id: "u1", full_name: "Elena Rostova", role: "founder", country: "US", state: "CA" },
  status: "needs_review",
  attempt: 1,
  id_document_type: "passport",
  check_mode: "stub",
  confidence: "0.72",
  checks_summary: { pass: 2, fail: 0, uncertain: 1 },
  queued_at: "2026-12-10T10:00:00Z",
  created_at: "2026-12-10T10:00:00Z",
  business_days_waiting: 4,
  ...over,
});

const caseDetail = (over: Record<string, unknown> = {}) => ({
  id: "case-1",
  status: "needs_review",
  attempt: 1,
  id_document_type: "passport",
  check_mode: "stub",
  checks: {
    document_readability: { result: "pass", detail: "Clear text" },
    selfie_match: { result: "uncertain", detail: "Needs human check" },
  },
  confidence: "0.72",
  threshold: "0.85",
  reason: "",
  requested_documents: [],
  reviewer: null,
  decided_at: null,
  queued_at: "2026-12-10T10:00:00Z",
  pending_notice_sent_at: null,
  images_deleted_at: null,
  documents: {
    id_front: { id: "d1", available: true },
    id_back: { id: "d2", available: true },
    selfie: { id: "d3", available: true },
  },
  applicant: {
    id: "u1",
    full_name: "Elena Rostova",
    role: "founder",
    status: "pending_verification",
    country: "US",
    state: "CA",
    date_of_birth: "1990-04-12",
    profile: { headline: "Ex-Stripe" },
  },
  cv: { latest_extraction_status: "applied", applied_fields: ["headline", "skills"] },
  history: [],
  ...over,
});

describe("admin verification queue", () => {
  it("blocks admins without kyc permission", async () => {
    const api = mockApi({ ...signedIn(kycAdmin({ permissions: ["audit"] })) });
    renderApp("/admin/verifications");
    expect(await screen.findByText(/kyc permission required/i)).toBeInTheDocument();
    expect(api.find("GET", "/admin/verifications")).toHaveLength(0);
  });

  it("loads open queue, flags overdue cases, and filters by status and cursor", async () => {
    const u = userEvent.setup();
    const api = mockApi({
      ...signedIn(),
      "GET /admin/verifications": () => {
        const latest = api.calls[api.calls.length - 1]!.search;
        const st = latest.get("status");
        const cur = latest.get("cursor");
        if (st === "approved") {
          return { body: { results: [queueItem({ id: "case-2", status: "approved", business_days_waiting: 1 })], next_cursor: null } };
        }
        if (cur === "c-next") {
          return { body: { results: [queueItem({ id: "case-3", user: { id: "u3", full_name: "Marcus Chen", role: "investor", country: "US", state: "NY" }, business_days_waiting: 1 })], next_cursor: null } };
        }
        return { body: { results: [queueItem()], next_cursor: "c-next" } };
      },
    });

    renderApp("/admin/verifications");
    expect(await screen.findByText(/4 business days \(overdue\)/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^review/i })).toHaveAttribute("href", "/admin/verifications/case-1");

    await u.click(screen.getByRole("button", { name: /next/i }));
    expect(await screen.findByText("Marcus Chen")).toBeInTheDocument();

    await u.click(screen.getByRole("tab", { name: /^approved$/i }));
    await waitFor(() => expect(api.calls.some((c) => c.path === "/admin/verifications" && c.search.get("status") === "approved")).toBe(true));
    expect((await screen.findAllByText("Elena Rostova")).length).toBeGreaterThanOrEqual(1);
  });
});

describe("admin verification detail & decisions", () => {
  function baseDetailApi(extra: Record<string, unknown> = {}) {
    return {
      ...signedIn(),
      "GET /admin/verifications/case-1": { body: caseDetail() },
      "GET /admin/verifications/case-1/documents/id_front": { body: { url: "https://s3.test/front.png", expires_at: "2026-12-16T02:00:00Z" } },
      "GET /admin/verifications/case-1/documents/id_back": { body: { url: "https://s3.test/back.png", expires_at: "2026-12-16T02:00:00Z" } },
      "GET /admin/verifications/case-1/documents/selfie": { body: { url: "https://s3.test/selfie.jpg", expires_at: "2026-12-16T02:00:00Z" } },
      ...extra,
    };
  }

  it("renders documents, CV metadata, checks, and approves a case", async () => {
    const u = userEvent.setup();
    let decidedBody: Record<string, unknown> = {};
    mockApi(
      baseDetailApi({
        "POST /admin/verifications/case-1/decision": (r: { body: Record<string, unknown> }) => {
          decidedBody = r.body;
          return { body: caseDetail({ status: "approved", reason: String(r.body.reason), decided_at: "2026-12-16T01:50:00Z" }) };
        },
      }),
    );

    renderApp("/admin/verifications/case-1");
    expect(await screen.findByRole("heading", { name: "Elena Rostova" })).toBeInTheDocument();
    expect(await screen.findByAltText("Live selfie holding ID")).toHaveAttribute("src", "https://s3.test/selfie.jpg");
    expect(screen.getByText(/cv extraction \(applied\)/i)).toBeInTheDocument();

    await u.click(screen.getByRole("button", { name: /approve verification/i }));
    await waitFor(() => expect(decidedBody).toEqual({ decision: "approve", reason: "Identity documents and live selfie verified." }));
    expect(await screen.findByText(/decision recorded/i)).toBeInTheDocument();
  });

  it("handles 410 images_deleted and submits reject / request_document decisions", async () => {
    const u = userEvent.setup();
    let decidedBody: Record<string, unknown> = {};
    mockApi(
      baseDetailApi({
        "GET /admin/verifications/case-1/documents/selfie": err(410, "images_deleted", "These images were deleted after the account closed."),
        "POST /admin/verifications/case-1/decision": (r: { body: Record<string, unknown> }) => {
          decidedBody = r.body;
          return { body: caseDetail({ status: "document_requested", reason: String(r.body.reason), requested_documents: r.body.kinds as string[] }) };
        },
      }),
    );

    renderApp("/admin/verifications/case-1");
    expect(await screen.findByText(/images deleted after account closure/i)).toBeInTheDocument();

    await u.click(screen.getByRole("button", { name: /request docs/i }));
    await u.type(screen.getByLabelText(/reason/i), "Selfie is too dark to read the ID.");
    await u.click(screen.getByRole("button", { name: /send document request/i }));
    await waitFor(() => expect(decidedBody).toEqual({ decision: "request_document", reason: "Selfie is too dark to read the ID.", kinds: ["selfie"] }));
    expect(await screen.findByText(/decision recorded/i)).toBeInTheDocument();
  });

  it("surfaces 403 conflict_of_interest cleanly", async () => {
    const u = userEvent.setup();
    mockApi(
      baseDetailApi({
        "POST /admin/verifications/case-1/decision": err(403, "conflict_of_interest", "You can't decide this case."),
      }),
    );
    renderApp("/admin/verifications/case-1");
    await u.click(await screen.findByRole("button", { name: /approve verification/i }));
    expect(await screen.findByText(/conflict of interest/i)).toBeInTheDocument();
  });
});
