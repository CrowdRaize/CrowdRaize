import fs from "node:fs";
import path from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { resolveAssetUrl } from "../api/client";
import type { PocSpec, SandboxRecord } from "../types/spec";

const FIXTURES_DIR = path.resolve(
  __dirname,
  "../../../../packages/poc-spec/poc_spec/fixtures/valid",
);

function loadAllValidFixtures(): Array<{ name: string; spec: PocSpec }> {
  const files = fs
    .readdirSync(FIXTURES_DIR)
    .filter((f) => f.endsWith(".json"))
    .sort();
  return files.map((file) => ({
    name: file,
    spec: JSON.parse(
      fs.readFileSync(path.join(FIXTURES_DIR, file), "utf-8"),
    ) as PocSpec,
  }));
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("apps/poc-web PoC renderer", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("resolves file:<uuid> and allowlisted https image URLs", () => {
    expect(
      resolveAssetUrl("abc1234567", "file:12345678-1234-1234-1234-123456789abc"),
    ).toBe("/api/abc1234567/assets/12345678-1234-1234-1234-123456789abc");
    expect(
      resolveAssetUrl("abc1234567", "https://images.unsplash.com/photo-1"),
    ).toBe("https://images.unsplash.com/photo-1");
    expect(resolveAssetUrl("abc1234567", "http://insecure.example/x.png")).toBeNull();
  });

  it("renders 404 poc_not_available cleanly with the required demo banner", async () => {
    window.history.pushState({}, "", "/badpoc1234");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      jsonResponse(
        {
          error: {
            code: "poc_not_available",
            message: "This demo is not available.",
          },
        },
        404,
      ),
    );

    render(<App />);

    expect(
      await screen.findByText("Demo — not a real product"),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { name: "This demo is not available." }),
    ).toBeInTheDocument();
  });

  it("renders all 10 valid poc_spec.v1 fixtures without errors", async () => {
    const fixtures = loadAllValidFixtures();
    expect(fixtures.length).toBe(10);

    for (const { name, spec } of fixtures) {
      window.history.pushState({}, "", `/poc0000001`);
      vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
        const url = String(input);
        if (url.includes("/spec")) {
          return jsonResponse({
            poc_id: "poc0000001",
            version: 1,
            published_at: "2026-12-10T00:00:00Z",
            spec,
            ai_generated: true,
          });
        }
        if (url.includes("/sandbox/state")) {
          return jsonResponse({
            persona: spec.personas[0]?.key ?? null,
            changed_records: 0,
            max_changed_records: 500,
          });
        }
        const entityMatch = /\/sandbox\/([^/?]+)/.exec(url);
        const entityKey = entityMatch?.[1] ?? "";
        return jsonResponse({
          results: spec.sample_data[entityKey] ?? [],
          total: (spec.sample_data[entityKey] ?? []).length,
        });
      });

      const { unmount } = render(<App />);
      const matches = await screen.findAllByText(spec.branding.product_name);
      expect(
        matches.length,
        `Failed to render product_name for ${name}`,
      ).toBeGreaterThan(0);
      expect(screen.getByText("Demo — not a real product")).toBeInTheDocument();
      unmount();
      vi.restoreAllMocks();
    }
  });

  it("forwards preview_token, renders preview badge, and supports CRUD, flows, and reset", async () => {
    const user = userEvent.setup();
    const fixtures = loadAllValidFixtures();
    const marketplace = fixtures.find((f) => f.name === "01_marketplace.json")!.spec;
    const dashboard = fixtures.find((f) => f.name === "02_saas_dashboard.json")!.spec;

    let services: SandboxRecord[] = [...(marketplace.sample_data.service ?? [])];
    let bookings: SandboxRecord[] = [...(marketplace.sample_data.booking ?? [])];
    let changedRecords = 0;
    let currentPersona = "customer";
    const fetchCalls: Array<{ url: string; method: string; credentials?: RequestCredentials }> = [];

    window.history.pushState({}, "", "/demo123456?preview_token=tok_abc");

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      fetchCalls.push({ url, method, credentials: init?.credentials });

      if (url.includes("/spec")) {
        return jsonResponse({
          poc_id: "demo123456",
          version: null,
          published_at: null,
          spec: dashboard,
          ai_generated: true,
          preview: true,
        });
      }
      if (url.includes("/sandbox/state")) {
        return jsonResponse({
          persona: currentPersona,
          changed_records: changedRecords,
          max_changed_records: 500,
        });
      }
      if (url.includes("/sandbox/persona") && method === "PUT") {
        const body = JSON.parse(String(init?.body)) as { persona: string };
        currentPersona = body.persona;
        return jsonResponse({ persona: currentPersona });
      }
      if (url.includes("/sandbox/reset") && method === "POST") {
        services = [...(marketplace.sample_data.service ?? [])];
        bookings = [...(marketplace.sample_data.booking ?? [])];
        changedRecords = 0;
        return jsonResponse(null, 204);
      }
      if (url.includes("/sandbox/service") && method === "POST") {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
        if (!body.title) {
          return jsonResponse(
            {
              error: {
                code: "validation_error",
                message: "Invalid input.",
                details: { fields: { title: ["Title is required."] } },
              },
            },
            422,
          );
        }
        const created: SandboxRecord = {
          id: "u-1",
          title: String(body.title),
          description: body.description ? String(body.description) : null,
          price: Number(body.price ?? 50),
          rating: body.rating ? Number(body.rating) : null,
          available: Boolean(body.available),
          next_date: null,
          category: String(body.category ?? "plumbing"),
          photo: null,
        };
        services = [...services, created];
        changedRecords += 1;
        return jsonResponse(created, 201);
      }
      if (url.includes("/sandbox/service")) {
        return jsonResponse({ results: services, total: services.length });
      }
      if (url.includes("/sandbox/booking")) {
        return jsonResponse({ results: bookings, total: bookings.length });
      }
      if (url.includes("/flows/book_service/run") && method === "POST") {
        const createdBooking: SandboxRecord = {
          id: "u-2",
          service_id: "svc-1",
          status: "confirmed",
          amount: 105,
        };
        bookings = [...bookings, createdBooking];
        changedRecords += 1;
        return jsonResponse({
          ok: true,
          persona: currentPersona,
          effects: [
            { type: "record_created", entity: "booking", record: createdBooking },
            {
              type: "payment_simulated",
              amount: 105,
              currency: "USD",
              label: "Service deposit",
            },
            { type: "toast", level: "success", message: "Booking confirmed!" },
            { type: "navigate", page: "services" },
          ],
        });
      }
      return jsonResponse({ error: { code: "not_found", message: "Not found." } }, 404);
    });

    render(<App />);

    expect(await screen.findByText("PulseMetrics")).toBeInTheDocument();
    expect(screen.getByText("Demo — not a real product")).toBeInTheDocument();
    expect(screen.getByText("Preview mode")).toBeInTheDocument();
    expect(screen.getByText("AI-generated")).toBeInTheDocument();

    // Every initial API call should forward preview_token=tok_abc and credentials: "include"
    expect(fetchCalls.length).toBeGreaterThan(0);
    for (const call of fetchCalls) {
      expect(call.url).toContain("preview_token=tok_abc");
      expect(call.credentials).toBe("include");
    }

    // Navigate to Services list page
    await user.click(screen.getByRole("button", { name: "Services" }));
    expect(window.location.search).toContain("preview_token=tok_abc");
    expect(await screen.findByText("Leak Repair")).toBeInTheDocument();

    // Open Create drawer and test 422 validation_error
    await user.click(screen.getByRole("button", { name: /New Service/i }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await screen.findByText("Title is required.")).toBeInTheDocument();

    // Fill required fields and create record
    await user.type(within(dialog).getByLabelText(/Title/i), "Drain Cleaning");
    await user.type(within(dialog).getByLabelText(/Price/i), "85");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await screen.findByText("Drain Cleaning")).toBeInTheDocument();

    // Navigate to Dashboard and verify widgets render live counts
    await user.click(screen.getByRole("button", { name: "Analytics" }));
    expect(await screen.findByText("Total Bookings")).toBeInTheDocument();
    expect(screen.getByText("By Status")).toBeInTheDocument();

    // Navigate to New Booking form and run flow effects
    await user.click(screen.getByRole("button", { name: "New Booking" }));
    const serviceSelect = await screen.findByLabelText(/Service/i);
    await user.selectOptions(serviceSelect, "svc-1");
    await user.type(screen.getByLabelText(/Amount/i), "100");
    await user.click(screen.getByRole("button", { name: "Submit" }));

    expect(await screen.findByText("Booking confirmed!")).toBeInTheDocument();
    expect(await screen.findByText("Payment simulated: Service deposit")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/demo123456/services");
    expect(window.location.search).toContain("preview_token=tok_abc");

    // Reset demo clears changes and refetches
    await user.click(screen.getByRole("button", { name: /Reset demo/i }));
    expect(
      await screen.findByText("Demo reset to initial sample data."),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText("Drain Cleaning")).not.toBeInTheDocument();
    });
  });
});
