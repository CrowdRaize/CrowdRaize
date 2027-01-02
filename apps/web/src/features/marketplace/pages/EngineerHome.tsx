import { Link } from "react-router";
import { Metric, Welcome } from "@/features/dashboards/components/Parts";
import { dollarsExact } from "@/features/dashboards/format";
import { usePayoutAccount } from "@/features/milestones/hooks";
import { formatDate } from "@/features/platform/format";
import { Alert } from "@/components/ui/Alert";
import { DidNotLoad, Panel } from "../components/Bits";
import { SellerListings } from "../components/SellerListings";
import { useEarnings, useSellerListings } from "../hooks";
import { NewAgentLink } from "./SellerPages";

/** The engineer's home: what the agents earned, what each of them needs, and whether money can be paid out. */
export function EngineerHome() {
  const earnings = useEarnings();
  const listings = useSellerListings();
  const account = usePayoutAccount();
  const rows = listings.data?.pages.flatMap((p) => p.results) ?? [];
  const attention = rows.filter((l) => l.status === "rejected" || l.status === "suspended").length;
  const fresh = listings.isSuccess && rows.length === 0;
  const total = earnings.data?.totals[0];
  const owed = (total?.pending_minor ?? 0) + (total?.held_minor ?? 0);
  return (
    <div className="flex flex-col gap-gutter-lg">
      <Welcome
        fresh={fresh}
        starter="You are set up as an engineer. Create an AI agent, send it to review, and sell it to founders and investors."
        returning={attention ? `${attention} of your agents need${attention === 1 ? "s" : ""} a look.` : "Here is how your agents are doing."}
      />
      {/* No account is an answer (`null`), so nothing is claimed while it loads or when it failed. */}
      {account.isSuccess && account.data?.status !== "active" && owed > 0 && (
        <Alert tone="warning" title="You have money waiting">Your earnings can&rsquo;t be paid out yet. <Link to="/settings/payouts" className="font-label underline">{account.data ? "Finish your payout account" : "Set up your payout account"}</Link></Alert>
      )}
      {earnings.isError && !earnings.data ? (
        <DidNotLoad error={earnings.error} onRetry={earnings.refetch} />
      ) : (
        <dl aria-label="Earnings" className="grid grid-cols-2 rounded-md border border-outline-variant bg-surface-card tabular-nums lg:grid-cols-4">
          <Metric label="Earned" value={earnings.data ? dollarsExact(total?.net_minor ?? 0) : "..."} note="After the CrowdRaise fee" />
          <Metric label="Next payout" value={earnings.data ? dollarsExact(total?.pending_minor ?? 0) : "..."} note={earnings.data && formatDate(earnings.data.next_payout_at)} tone="primary" />
          <Metric label="On hold" value={earnings.data ? dollarsExact(total?.held_minor ?? 0) : "..."} note="Until the refund time is over" />
          <Metric label="Paid out" value={earnings.data ? dollarsExact(total?.paid_out_minor ?? 0) : "..."} />
        </dl>
      )}
      <Panel title="Your agents" aside={<div className="flex flex-wrap items-center gap-gutter-md"><Link to="/seller/earnings" className="font-label text-label-md text-primary hover:underline">Earnings by agent →</Link><NewAgentLink /></div>}>
        <SellerListings />
      </Panel>
    </div>
  );
}
