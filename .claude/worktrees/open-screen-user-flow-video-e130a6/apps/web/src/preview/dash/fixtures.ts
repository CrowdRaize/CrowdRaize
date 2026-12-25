// Mock data for DASH previews. Shapes follow OQ-FE-75 defaults: money as {currency: amount_minor}.
export type Money = Record<string, number>;
export const usd = (minor: number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(
    minor / 100,
  );
export const money = (m: Money) =>
  Object.keys(m).length
    ? Object.entries(m)
        .map(([c, v]) =>
          new Intl.NumberFormat("en-US", { style: "currency", currency: c }).format(
            v / 100,
          ),
        )
        .join(", ")
    : "$0.00";

export const founderMetrics: { id: string; label: string; value: Money | number; note?: string; delta?: string }[] = [
  { id: "raised", label: "Total raised", value: { USD: 18_500_000 }, note: "Net of platform fees", delta: "+$25,000.00 vs previous 30 days" },
  { id: "held", label: "Held payment", value: { USD: 6_200_000 }, delta: "+$12,000.00 vs previous 30 days" },
  { id: "released", label: "Released", value: { USD: 9_400_000 }, delta: "+$31,000.00 vs previous 30 days" },
  { id: "fees", label: "Platform fees deducted", value: { USD: 925_000 } },
  { id: "committed", label: "Committed", value: { USD: 25_000_000 } },
  { id: "investors", label: "Active investors", value: 7, delta: "2 more than previous 30 days" },
  { id: "contracts", label: "Active contracts", value: 3 },
  { id: "offers", label: "Pending offers", value: 2 },
];
export const founderStartups = [
  { id: "s1", name: "Loom Labs", status: "Raising", raised: 18_500_000, target: 30_000_000, round: "Seed", views: 214 },
  { id: "s2", name: "Tidepool Energy", status: "Draft", raised: 0, target: 12_000_000, round: "Pre-seed", views: 0 },
];
export const founderContracts = [
  { id: "c1", investor: "Crescent Ventures", milestone: "Product discovery", due: "Dec 18, 2026", days: 14, state: "Active" },
  { id: "c2", investor: "Northbridge Capital", milestone: "Prototype build", due: "Jan 9, 2027", days: 36, state: "Active" },
  { id: "c3", investor: "Omar Siddiqui", milestone: "Cooling-off period", due: "Dec 7, 2026", days: 3, state: "Cooling-off" },
];
export const timeline = [
  { id: "t1", label: "Product discovery", status: "Approved", at: "Nov 28" },
  { id: "t2", label: "Prototype build", status: "In progress", at: "Jan 9" },
  { id: "t3", label: "Pilot launch", status: "Not started", at: "Mar 14" },
];
export type Range = "7d" | "30d" | "90d" | "12m";
export const rangeLabel: Record<Range, string> = { "7d": "7 days", "30d": "30 days", "90d": "90 days", "12m": "12 months" };
// current vs previous period, minor units of USD, as in DashboardPoint
export const fundingByRange: Record<Range, { m: string; v: number; p: number }[]> = {
  "7d": [{ m: "Mon", v: 17_200_000, p: 15_900_000 }, { m: "Tue", v: 17_200_000, p: 16_000_000 }, { m: "Wed", v: 17_800_000, p: 16_000_000 }, { m: "Thu", v: 17_800_000, p: 16_000_000 }, { m: "Fri", v: 18_100_000, p: 16_000_000 }, { m: "Sat", v: 18_100_000, p: 16_000_000 }, { m: "Sun", v: 18_500_000, p: 16_000_000 }],
  "30d": [{ m: "W1", v: 14_000_000, p: 11_000_000 }, { m: "W2", v: 15_500_000, p: 11_500_000 }, { m: "W3", v: 16_800_000, p: 12_500_000 }, { m: "W4", v: 18_500_000, p: 14_000_000 }],
  "90d": [{ m: "Sep", v: 8_000_000, p: 3_000_000 }, { m: "Oct", v: 12_500_000, p: 5_500_000 }, { m: "Nov", v: 16_000_000, p: 8_000_000 }, { m: "Dec", v: 18_500_000, p: 12_500_000 }],
  "12m": [{ m: "Jan", v: 0, p: 0 }, { m: "Mar", v: 0, p: 0 }, { m: "May", v: 0, p: 0 }, { m: "Jun", v: 0, p: 0 }, { m: "Jul", v: 2_000_000, p: 0 }, { m: "Aug", v: 5_500_000, p: 0 }, { m: "Sep", v: 8_000_000, p: 0 }, { m: "Oct", v: 12_500_000, p: 0 }, { m: "Nov", v: 16_000_000, p: 0 }, { m: "Dec", v: 18_500_000, p: 0 }],
};
export const activity = [
  { id: "a1", text: "Crescent Ventures funded the first payment", at: "2h ago" },
  { id: "a2", text: "Milestone “Product discovery” approved", at: "6d ago" },
  { id: "a3", text: "Northbridge Capital sent an offer on Loom Labs", at: "6d ago" },
];

export const investorMetrics: { id: string; label: string; value: Money | string }[] = [
  { id: "deployed", label: "Capital deployed", value: { USD: 12_000_000 } },
  { id: "released", label: "Released", value: { USD: 7_500_000 } },
  { id: "held", label: "Held payment balance", value: { USD: 4_500_000 } },
  { id: "fees", label: "Fees paid", value: { USD: 600_000 } },
  { id: "returns", label: "Total returns", value: { USD: 1_350_000 } },
  { id: "roi", label: "ROI", value: "11.25%" },
];
export type Health = "on_track" | "at_risk" | "off_track" | "unknown";
export const healthLabel: Record<Health, string> = {
  on_track: "On track", at_risk: "At risk", off_track: "Off track", unknown: "Unknown",
};
export const portfolioHealth = { worst: "at_risk" as Health, counts: { on_track: 1, at_risk: 1, off_track: 0, unknown: 1 } };
export const investments = [
  { id: "i1", startup: "Loom Labs", health: "on_track" as Health, deployed: 5_000_000, held: 1_500_000, released: 3_500_000, returns: 600_000, next: "Prototype build, due Jan 9", last: "Distribution of $6,000.00 on Nov 30" },
  { id: "i2", startup: "Tidepool Energy", health: "at_risk" as Health, deployed: 4_000_000, held: 2_000_000, released: 2_000_000, returns: 450_000, next: "Pilot site survey, due Dec 20", last: "Distribution of $4,500.00 on Nov 12" },
  { id: "i3", startup: "Kiln Robotics", health: "unknown" as Health, deployed: 3_000_000, held: 1_000_000, released: 2_000_000, returns: 300_000, next: "Design freeze, due Feb 2", last: "No distributions yet" },
];

export const progress = {
  startup: "Loom Labs",
  health: "at_risk" as Health,
  fetched: "4 minutes ago",
  stale: false,
  jira: {
    sprint: "Sprint 14", start: "Nov 24", end: "Dec 8", completion: 58, expected: 79,
    open: 17,
    velocity: [{ s: "S10", p: 24 }, { s: "S11", p: 28 }, { s: "S12", p: 26 }, { s: "S13", p: 31 }, { s: "S14", p: 18 }],
    blockers: ["Payment webhook retries failing in staging", "Waiting on legal copy for the checkout page"],
    issues: [
      { key: "LOOM-412", title: "Ship pitch export to PDF", status: "Done" },
      { key: "LOOM-418", title: "Investor invite email template", status: "In review" },
      { key: "LOOM-421", title: "Fix webhook retry backoff", status: "Blocked" },
    ],
  },
  notion: {
    pages: { Draft: 3, "In review": 2, Approved: 6 } as Record<string, number>,
    notes: ["Discovery findings approved by both parties on Nov 28.", "Prototype scope agreed; pilot partner call set for Dec 12."],
  },
};

export type ProviderState = "not_connected" | "connecting" | "connected" | "error";
export const providers = [
  { id: "jira", name: "Jira", blurb: "Sprint, velocity and issues, read-only.", resources: ["Loom Labs board", "Platform board", "Infra board"] },
  { id: "notion", name: "Notion", blurb: "Page statuses and milestone notes, read-only.", resources: ["Loom Labs workspace", "Milestone notes"] },
];
