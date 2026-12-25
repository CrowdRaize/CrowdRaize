import { Search } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router";
import { useDeals } from "@/features/deals/hooks";

const MAX_SUGGESTIONS = 5;

/** Header search on the home screens and Discover Startups: investors search startups, founders search their deals. */
export function HeaderSearch({ target }: { target: "deals" | "discover" }) {
  const { pathname } = useLocation();
  const [params, setParams] = useSearchParams();
  const onDiscover = target === "discover" && pathname === "/discover";
  const [q, setQ] = useState(() => (onDiscover ? (params.get("q") ?? "") : ""));
  const [open, setOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const listId = useId();

  useEffect(() => {
    if (onDiscover) setQ(params.get("q") ?? "");
  }, [onDiscover, params]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const term = q.trim();
  const needle = term.toLowerCase();
  const deals = useDeals();
  const matches =
    target === "deals" && needle
      ? (deals.data?.pages.flatMap((p) => p.results) ?? [])
          .filter((d) => `${d.startup.name} ${d.counterpart.full_name}`.toLowerCase().includes(needle))
          .slice(0, MAX_SUGGESTIONS)
      : [];
  const allHref = term ? `/${target}?q=${encodeURIComponent(term)}` : `/${target}`;
  const showList = open && term.length > 0 && !onDiscover;

  return (
    <form
      role="search"
      className="relative w-full max-w-[460px]"
      onSubmit={(e) => {
        e.preventDefault();
        setOpen(false);
        if (!onDiscover) navigate(allHref);
      }}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
    >
      <Search className="pointer-events-none absolute left-3 top-1/2 h-[18px] w-[18px] -translate-y-1/2 text-on-surface-muted" aria-hidden="true" />
      <input
        ref={inputRef}
        type="search"
        value={q}
        onChange={(e) => {
          const val = e.target.value;
          setQ(val);
          setOpen(true);
          if (onDiscover) {
            setParams(
              (prev) => {
                const next = new URLSearchParams(prev);
                if (val.trim()) next.set("q", val);
                else next.delete("q");
                return next;
              },
              { replace: true },
            );
          }
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
        }}
        aria-label={target === "discover" ? "Search startups" : "Search deals"}
        aria-expanded={showList}
        aria-controls={showList ? listId : undefined}
        placeholder={target === "discover" ? "Search startups by name, industry or stage" : "Search deals by startup or person"}
        className="h-10 w-full rounded border border-outline-variant bg-surface pl-10 pr-20 text-body-md text-on-surface placeholder:text-on-surface-muted focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
      />
      <button
        type="button"
        onClick={() => inputRef.current?.focus()}
        aria-label="Focus search with Control+K"
        className="absolute right-2 top-1/2 -translate-y-1/2 rounded border border-outline-variant bg-surface-muted px-2 py-0.5 font-mono text-label-sm text-on-surface-muted hover:text-on-surface"
      >
        Ctrl+K
      </button>
      {showList && (
        <ul id={listId} role="listbox" aria-label="Search results" className="absolute left-0 right-0 top-full z-20 mt-1 overflow-hidden rounded border border-outline-variant bg-surface-card shadow-card">
          {matches.map((d) => (
            <li key={d.id} role="option" aria-selected={false}>
              <Link to={`/deals/${d.id}`} onClick={() => setOpen(false)} className="flex flex-col px-3 py-2 text-body-md hover:bg-surface-muted focus:bg-surface-muted focus:outline-none">
                <span className="font-label text-label-lg text-on-surface">{d.startup.name}</span>
                <span className="text-body-sm text-on-surface-muted">{d.counterpart.full_name}</span>
              </Link>
            </li>
          ))}
          {target === "deals" && needle && !deals.isPending && matches.length === 0 && (
            <li role="option" aria-selected={false} className="px-3 py-2 text-body-sm text-on-surface-muted">
              No deals match &ldquo;{term}&rdquo;
            </li>
          )}
          <li role="option" aria-selected={false}>
            <Link to={allHref} onClick={() => setOpen(false)} className="block px-3 py-2 font-label text-label-md text-primary hover:bg-surface-muted focus:bg-surface-muted focus:outline-none">
              {target === "discover" ? `Search startups for “${term}”` : `See all deals matching “${term}”`}
            </Link>
          </li>
        </ul>
      )}
    </form>
  );
}
