import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

const founder = me({ id: "u-founder", role: "founder", status: "active", full_name: "Jordan Vance", email: "jordan@vance.io" });
const investor = me({ id: "u-inv", role: "investor", status: "active", full_name: "Morgan Lee", email: "morgan@fund.io" });
const signedIn = (u = founder) => ({ "POST /auth/token/refresh": { body: tokens(u) } });

const founderProfileBody = {
  role: "founder",
  profile: {
    full_name: "Jordan Vance",
    country: "US",
    state: "CA",
    phone: "+14155550123",
    date_of_birth: "1990-04-12",
    headline: "Ex-Stripe Staff Engineer",
    background: "9 years building treasury APIs.",
    skills: ["Python", "TypeScript"],
    education: [{ institution: "Stanford University", degree: "B.S. CS", year: 2016 }],
    startup_history: [],
    links: { linkedin: "https://linkedin.com/in/jordanvance", github: "https://github.com/jvance" },
  },
  completeness_pct: 100,
  missing_fields: [],
};

describe("my profile (/profile)", () => {
  it("shows My profile in the account menu and renders name, email, personal details, links, and listed startups", async () => {
    const u = userEvent.setup();
    let patched: Record<string, unknown> = {};
    mockApi({
      ...signedIn(founder),
      "GET /onboarding/profile": { body: founderProfileBody },
      "GET /startups": {
        body: {
          results: [
            {
              id: "st-1",
              name: "LedgerMesh",
              slug: "ledgermesh",
              tagline: "Real-time treasury rails",
              industry: "fintech",
              stage: "seed",
              status: "published",
              funding_ask_minor: 150000000,
              currency: "USD",
              equity_offered_pct: "10.00",
              live_demo_url: null,
              moderation_state: "visible",
              published_at: "2026-12-10T00:00:00Z",
              version: 1,
              created_at: "2026-12-01T00:00:00Z",
              updated_at: "2026-12-10T00:00:00Z",
              is_owner: true,
              progress_pct: 100,
              next_action: "view_pitch_page",
            },
          ],
          next_cursor: null,
        },
      },
      "PATCH /onboarding/profile": (r) => {
        patched = r.body;
        return { body: { ...founderProfileBody, profile: { ...founderProfileBody.profile, ...r.body } } };
      },
      "GET /auth/me": { body: founder },
    });

    renderApp("/profile");
    expect(await screen.findByRole("heading", { name: "Jordan Vance" })).toBeInTheDocument();
    expect(screen.getAllByText("jordan@vance.io").length).toBeGreaterThanOrEqual(1);
    expect(await screen.findByText(/ex-stripe staff engineer/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /linkedin: https:\/\/linkedin\.com\/in\/jordanvance/i })).toBeInTheDocument();
    expect(await screen.findByText("LedgerMesh")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /view marketplace listing/i })).toHaveAttribute("href", "/pitch/st-1");

    // Account menu has "My profile"
    await u.click(screen.getByRole("button", { name: /account menu/i }));
    expect(screen.getByRole("menuitem", { name: /my profile/i })).toHaveAttribute("href", "/profile");

    // Edit profile & links
    await u.click(screen.getByRole("button", { name: /edit profile/i }));
    const website = screen.getByLabelText(/^website/i);
    await u.type(website, "https://ledgermesh.ai");
    await u.click(screen.getByRole("button", { name: /save profile/i }));
    await waitFor(() => expect(patched.links).toEqual({ linkedin: "https://linkedin.com/in/jordanvance", website: "https://ledgermesh.ai", github: "https://github.com/jvance" }));
  });
});

describe("investor browsing founder profile", () => {
  it("opens founder profile from discovery marketplace card and displays social links and listed startups", async () => {
    const u = userEvent.setup();
    mockApi({
      ...signedIn(investor),
      "GET /matching/feed": {
        body: {
          results: [
            {
              startup_id: "st-1",
              name: "LedgerMesh",
              tagline: "Real-time treasury rails",
              industry: "fintech",
              stage: "seed",
              funding_ask_minor: 150000000,
              currency: "USD",
              equity_offered_pct: "10.00",
              score: 92,
              match_pct: 92,
              has_live_poc: false,
              published_at: "2026-12-10T00:00:00Z",
              founder: {
                id: "u-founder",
                display_name: "Jordan V.",
                headline: "Ex-Stripe Staff Engineer",
                links: { linkedin: "https://linkedin.com/in/jordanvance" },
              },
            },
          ],
          next_cursor: null,
          meta: {
            disclaimer: "Info only",
            advisory_scope: "information_only",
            ai_generated: false,
            profile_completeness_pct: 100,
            profile_complete: true,
            scores_refreshing: false,
            accreditation_status: "verified",
          },
        },
      },
      "GET /users/u-founder/profile": {
        body: {
          id: "u-founder",
          full_name: "Jordan Vance",
          role: "founder",
          country: "US",
          state: "CA",
          headline: "Ex-Stripe Staff Engineer",
          background: "9 years building treasury APIs.",
          skills: ["Python", "TypeScript"],
          education: [],
          startup_history: [],
          links: { linkedin: "https://linkedin.com/in/jordanvance" },
          startups: [
            {
              id: "st-1",
              name: "LedgerMesh",
              tagline: "Real-time treasury rails",
              industry: "fintech",
              stage: "seed",
              status: "published",
              funding_ask_minor: 150000000,
              currency: "USD",
              equity_offered_pct: "10.00",
              has_live_poc: false,
              published_at: "2026-12-10T00:00:00Z",
            },
          ],
        },
      },
    });

    renderApp("/discover");
    const link = await screen.findByRole("link", { name: /founder profile/i });
    expect(link).toHaveAttribute("href", "/founders/u-founder");
    await u.click(link);
    expect(await screen.findByRole("heading", { name: "Jordan Vance" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /linkedin/i })).toHaveAttribute("href", "https://linkedin.com/in/jordanvance");
    expect(screen.getByRole("link", { name: /view startup and pitch/i })).toHaveAttribute("href", "/pitch/st-1");
  });
});
