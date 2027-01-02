import { Bot, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { EmptyState } from "@/features/milestones/components/Bits";
import { Loading } from "@/features/startups/components/LoadState";
import { SelectField } from "@/features/startups/components/StartupFields";
import { Badge, DidNotLoad, LoadMore, PageTitle, Rating, perRun, priceText } from "../components/Bits";
import { CATEGORY_LABEL, DELIVERY_LABEL, SORT_OPTIONS } from "../constants";
import { useListings } from "../hooks";
import type { ListingCard } from "../types";

function Card({ a }: { a: ListingCard }) {
  return (
    <li className="relative flex flex-col gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-gutter-lg transition-colors focus-within:border-primary hover:border-primary">
      <div className="flex flex-wrap gap-1.5">
        <Badge>{CATEGORY_LABEL[a.category]}</Badge>
        <Badge tone="bg-primary-container text-on-primary-container">{DELIVERY_LABEL[a.delivery]}</Badge>
      </div>
      <h2 className="break-words font-headline text-headline-sm">
        <Link to={`/marketplace/${a.id}`} className="after:absolute after:inset-0 focus-visible:outline-none">{a.title}</Link>
      </h2>
      <p className="text-body-sm text-on-surface-muted">By {a.seller_name || "a CrowdRaise engineer"}</p>
      <Rating avg={a.rating_avg} count={a.rating_count} />
      <p className="mt-auto border-t border-outline-variant pt-gutter-sm text-body-md">
        <span className="font-label">{priceText(a)}</span>
        {!a.display && a.delivery === "hosted" && <span className="text-body-sm text-on-surface-muted"> · {perRun(a.per_run_fee_minor)}</span>}
      </p>
    </li>
  );
}

/** Agents on sale. Every filter is in the address, so a search can be shared and the back button works. */
export function MarketplacePage() {
  const [params, setParams] = useSearchParams();
  const get = (name: string) => params.get(name) ?? "";
  const q = get("q");
  const [text, setText] = useState(q);
  useEffect(() => setText(q), [q]);
  const set = (name: string, value: string) =>
    setParams((now) => {
      const next = new URLSearchParams(now);
      if (value) next.set(name, value);
      else next.delete(name);
      return next;
    });
  const filters = Object.fromEntries(["q", "category", "delivery", "sort", "min_rating"].flatMap((name) => (get(name) ? [[name, get(name)]] : [])));
  const list = useListings(filters);
  const rows = list.data?.pages.flatMap((p) => p.results) ?? [];
  const filtered = Object.keys(filters).some((name) => name !== "sort");
  return (
    <div className="flex flex-col gap-gutter-lg">
      <PageTitle
        title="Agent marketplace"
        sub="AI agents built by engineers on CrowdRaise. Use them for outreach, content, support and more."
        aside={
          <nav aria-label="Marketplace" className="flex gap-gutter-md font-label text-label-lg text-primary">
            <Link to="/marketplace/purchases" className="hover:underline">My agents</Link>
            <Link to="/marketplace/credits" className="hover:underline">Credits</Link>
          </nav>
        }
      />
      <search className="grid grid-cols-2 items-end gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-md lg:grid-cols-4">
        <form
          className="flex items-end gap-gutter-sm col-span-2 lg:col-span-4"
          onSubmit={(e) => {
            e.preventDefault();
            set("q", text.trim());
          }}
        >
          <div className="flex-1"><TextField type="search" label="Search" maxLength={100} placeholder="What should the agent do?" icon={<Search className="h-4 w-4" aria-hidden="true" />} value={text} onChange={(e) => setText(e.target.value)} /></div>
          <Button type="submit" className="w-auto">Search</Button>
        </form>
        <SelectField label="Category" options={Object.entries(CATEGORY_LABEL)} placeholder="All categories" value={get("category")} onChange={(e) => set("category", e.target.value)} />
        <SelectField label="How it works" options={Object.entries(DELIVERY_LABEL)} placeholder="Any" value={get("delivery")} onChange={(e) => set("delivery", e.target.value)} />
        <SelectField label="Rating" options={[["4", "4 stars and up"], ["3", "3 stars and up"]]} placeholder="Any" value={get("min_rating")} onChange={(e) => set("min_rating", e.target.value)} />
        <SelectField label="Sort by" options={SORT_OPTIONS} placeholder={q ? "Best match" : "Recommended"} value={get("sort")} onChange={(e) => set("sort", e.target.value)} />
      </search>
      {list.isPending ? (
        <Loading label="Loading agents..." />
      ) : list.isError && !list.data ? (
        <DidNotLoad error={list.error} onRetry={list.refetch} />
      ) : rows.length === 0 ? (
        <EmptyState icon={<Bot className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />} title={filtered ? "No agents match" : "No agents yet"}>
          {filtered ? <button type="button" className="font-label text-label-lg text-primary underline" onClick={() => setParams({})}>Clear the search and filters</button> : "The first agents appear here as soon as they pass the review."}
        </EmptyState>
      ) : (
        <ul className="grid grid-cols-1 gap-gutter-lg md:grid-cols-2 xl:grid-cols-3">{rows.map((a) => <Card key={a.id} a={a} />)}</ul>
      )}
      <LoadMore query={list} />
    </div>
  );
}
