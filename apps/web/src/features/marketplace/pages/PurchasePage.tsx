import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { DownloadPanel, ProblemPanel, ReviewPanel } from "../components/AfterPurchase";
import { DidNotLoad, PageTitle } from "../components/Bits";
import { RunForm, RunHistory, RunResult } from "../components/RunPanel";
import { DELIVERY_LABEL } from "../constants";
import { usePurchase } from "../hooks";
import type { PurchaseDetail } from "../types";

function Unpaid({ purchase: p, result }: { purchase: PurchaseDetail; result: string | null }) {
  if (p.payment_started_at) return <Alert tone="info" title="Your payment is on its way">A bank payment takes a few days. You get access as soon as it arrives.</Alert>;
  if (result === "success") return <Alert tone="info" title="Confirming your payment">This takes a moment. The page updates by itself.</Alert>;
  return (
    <Alert tone="warning" title="This agent is not paid yet">
      {p.checkout_url ? <a href={p.checkout_url} className="font-label underline">Continue to the payment page</a> : <Link to={`/marketplace/${p.listing_id}`} className="font-label underline">Go back to the agent to buy it</Link>}
    </Alert>
  );
}

/** One agent I have. `/runs/:runId` shows a result above the form; the payment page returns here with `?result=`. */
export function PurchasePage() {
  const { id = "", runId } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const result = params.get("result");
  const purchase = usePurchase(id, result === "success");
  const p = purchase.data;
  if (purchase.isPending) return <Loading label="Loading your agent..." />;
  if (!p) return <DidNotLoad error={purchase.error} onRetry={purchase.refetch} />;
  const hosted = p.delivery === "hosted";
  return (
    <div className="flex flex-col gap-gutter-lg">
      <Link to="/marketplace/purchases" className="w-fit font-label text-label-md text-primary hover:underline">← My agents</Link>
      <PageTitle title={p.title} sub={`${DELIVERY_LABEL[p.delivery]} · Version ${p.version}${p.paid_at ? ` · yours since ${formatDate(p.paid_at)}` : ""}`} aside={<Link to={`/marketplace/${p.listing_id}`} className="font-label text-label-md text-primary hover:underline">About this agent →</Link>} />
      {p.status === "pending" && <Unpaid purchase={p} result={result} />}
      <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-[1fr_340px]">
        <div className="flex min-w-0 flex-col gap-gutter-lg">
          {runId && <RunResult key={runId} purchase={p} runId={runId} />}
          {p.has_access && (hosted ? <RunForm purchase={p} onStarted={(run) => void navigate(`/marketplace/purchases/${p.id}/runs/${run}`)} /> : <DownloadPanel purchase={p} />)}
          {p.has_access && p.status === "delivered" && <ReviewPanel purchase={p} />}
        </div>
        <aside className="flex min-w-0 flex-col gap-gutter-lg">
          {hosted && p.paid_at && <RunHistory purchaseId={p.id} current={runId} />}
          <ProblemPanel purchase={p} />
        </aside>
      </div>
    </div>
  );
}
