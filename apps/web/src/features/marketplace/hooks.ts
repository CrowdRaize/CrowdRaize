import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useKeyedPost } from "@/features/milestones/hooks";
import type { Page } from "@/features/platform/types";
import { api } from "@/lib/api";
import type { AdminCard, AdminDecision, AdminListing, Checkout, CreditLine, Credits, Download, Earnings, Listing, ListingCard, ListingInput, Purchase, PurchaseDetail, Refund, Review, Run, RunRow, SellerCard, SellerListing, Values } from "./types";

export const k = {
  all: ["marketplace"] as const,
  search: (q: Filters) => ["marketplace", "search", q] as const,
  listing: (id: string) => ["marketplace", "listing", id] as const,
  reviews: (id: string) => ["marketplace", "listing", id, "reviews"] as const,
  purchases: ["marketplace", "purchases"] as const,
  purchase: (id: string) => ["marketplace", "purchases", id] as const,
  runs: (id: string) => ["marketplace", "purchases", id, "runs"] as const,
  run: (id: string) => ["marketplace", "run", id] as const,
  credits: ["marketplace", "credits"] as const,
  history: ["marketplace", "credits", "history"] as const,
  mine: ["marketplace", "seller"] as const,
  sellerListing: (id: string) => ["marketplace", "seller", id] as const,
  earnings: ["marketplace", "seller", "earnings"] as const,
  queue: (status: string) => ["marketplace", "admin", status] as const,
  adminListing: (id: string) => ["marketplace", "admin", "listing", id] as const,
};

export type Filters = { q?: string; category?: string; delivery?: string; sort?: string; min_rating?: string };

const pages = { initialPageParam: null as string | null, getNextPageParam: (last: { next_cursor: string | null }) => last.next_cursor };
const usePages = <T>(queryKey: readonly unknown[], path: string, query: Filters | { status: string } = {}) =>
  useInfiniteQuery({ ...pages, queryKey, queryFn: ({ pageParam }) => api<Page<T>>(path, { query: { ...query, cursor: pageParam } }) });

// --- Buyers ---
export const useListings = (filters: Filters) => usePages<ListingCard>(k.search(filters), "/marketplace/listings", filters);
export const useListing = (id: string) => useQuery({ queryKey: k.listing(id), queryFn: () => api<Listing>(`/marketplace/listings/${id}`) });
export const useReviews = (id: string) => usePages<Review>(k.reviews(id), `/marketplace/listings/${id}/reviews`);
export const usePurchases = () => usePages<Purchase>(k.purchases, "/marketplace/purchases");
/** `poll`: the buyer just came back from the payment page, and the payment is confirmed a moment later. */
export const usePurchase = (id: string, poll = false) =>
  useQuery({ queryKey: k.purchase(id), queryFn: () => api<PurchaseDetail>(`/marketplace/purchases/${id}`), refetchInterval: (q) => (poll && q.state.data?.status === "pending" ? 3_000 : false) });

const isGoing = (r?: Pick<Run, "status">) => r?.status === "queued" || r?.status === "running";
export const useRuns = (purchaseId: string) =>
  useInfiniteQuery({
    ...pages,
    queryKey: k.runs(purchaseId),
    queryFn: ({ pageParam }) => api<Page<RunRow>>(`/marketplace/purchases/${purchaseId}/runs`, { query: { cursor: pageParam } }),
    refetchInterval: (q) => (q.state.data?.pages.some((p) => p.results.some(isGoing)) ? 3_000 : false),
  });
export const useRun = (id: string) => useQuery({ queryKey: k.run(id), queryFn: () => api<Run>(`/marketplace/runs/${id}`), refetchInterval: (q) => (isGoing(q.state.data) ? 2_000 : false) });

export const useRefresh = (...keys: (readonly unknown[])[]) => {
  const qc = useQueryClient();
  return () => Promise.all(keys.map((queryKey) => qc.invalidateQueries({ queryKey })));
};

export const useBuy = (listingId: string) => useKeyedPost<string | null, Checkout>((startup_id) => ({ path: `/marketplace/listings/${listingId}/buy`, body: { startup_id } }), useRefresh(k.purchases, k.listing(listingId)));
export const useStartRun = (purchaseId: string) => useKeyedPost<Values, { run_id: string }>((inputs) => ({ path: `/marketplace/purchases/${purchaseId}/runs`, body: { inputs } }), useRefresh(k.runs(purchaseId), k.credits));
export const useRefund = (purchaseId: string) => useKeyedPost<string, Refund>((reason) => ({ path: `/marketplace/purchases/${purchaseId}/refund`, body: { reason } }), useRefresh(k.purchases, k.all));
export const useDispute = (purchaseId: string) =>
  useKeyedPost<string, { id: string }>((reason) => ({ path: "/disputes", body: { subject_type: "purchase", subject_id: purchaseId, reason, requested_outcome: "refund" } }), useRefresh(k.purchase(purchaseId)));
/** A link works for five minutes and counts as the download, so it is fetched on the click and never kept. */
export const useDownload = (purchaseId: string) =>
  useMutation({ mutationFn: (latest: boolean) => api<Download>(`/marketplace/purchases/${purchaseId}/download`, { query: latest ? { version: "latest" } : undefined }), onSuccess: useRefresh(k.purchases) });
export const useSaveReview = (purchase: Pick<Purchase, "id" | "listing_id" | "review_id">) =>
  useMutation({
    mutationFn: (body: { rating: number; text: string }) =>
      purchase.review_id
        ? api<Review>(`/marketplace/reviews/${purchase.review_id}`, { method: "PATCH", body })
        : api<Review>(`/marketplace/listings/${purchase.listing_id}/reviews`, { method: "POST", body: { ...body, purchase_id: purchase.id } }),
    onSuccess: useRefresh(k.purchases, k.listing(purchase.listing_id)),
  });

export const useCredits = (poll = false) => useQuery({ queryKey: k.credits, queryFn: () => api<Credits>("/marketplace/credits"), refetchInterval: poll ? 4_000 : false });
export const useCreditHistory = () => usePages<CreditLine>(k.history, "/marketplace/credits/history");
export const useTopUp = () => useKeyedPost<number, { top_up_id: string; checkout_url: string }>((amount_minor) => ({ path: "/marketplace/credits/top-up", body: { amount_minor } }), useRefresh(k.credits));

// --- Sellers ---
const SELLER = "/marketplace/seller/listings";
export const useSellerListings = () => usePages<SellerCard>(k.mine, SELLER);
export const useSellerListing = (id: string | undefined) => useQuery({ queryKey: k.sellerListing(id ?? ""), enabled: Boolean(id), queryFn: () => api<SellerListing>(`${SELLER}/${id}`) });
export const useEarnings = () => useQuery({ queryKey: k.earnings, queryFn: () => api<Earnings>("/marketplace/seller/earnings") });

export function useSaveListing() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ current, body }: { current?: SellerListing; body: ListingInput }) =>
      current ? api<SellerListing>(`${SELLER}/${current.id}`, { method: "PATCH", body: { ...body, version: current.version } }) : api<SellerListing>(SELLER, { method: "POST", body }),
    onSuccess: (saved) => {
      qc.setQueryData(k.sellerListing(saved.id), saved);
      return qc.invalidateQueries({ queryKey: k.mine, exact: true });
    },
  });
}
export const useListingAction = (id: string) =>
  useMutation({
    mutationFn: (action: "submit" | "unpublish" | "delete"): Promise<unknown> => (action === "delete" ? api<void>(`${SELLER}/${id}`, { method: "DELETE" }) : api<SellerListing>(`${SELLER}/${id}/${action}`, { method: "POST" })),
    onSuccess: useRefresh(k.all),
  });

// --- Admins ---
const ADMIN = "/admin/marketplace/listings";
export const useQueue = (status: string, enabled: boolean) =>
  useInfiniteQuery({ ...pages, enabled, queryKey: k.queue(status), queryFn: ({ pageParam }) => api<Page<AdminCard>>(ADMIN, { query: { status, cursor: pageParam } }) });
export const useAdminListing = (id: string, enabled: boolean) => useQuery({ queryKey: k.adminListing(id), enabled, queryFn: () => api<AdminListing>(`${ADMIN}/${id}`) });
export const useAdminDecision = (id: string) => useKeyedPost<AdminDecision, AdminCard>((body) => ({ path: `${ADMIN}/${id}/decision`, body }), useRefresh([...k.all, "admin"]));
