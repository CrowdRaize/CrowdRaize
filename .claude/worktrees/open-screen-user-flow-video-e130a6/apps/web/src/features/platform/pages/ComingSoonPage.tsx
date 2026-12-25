import { Construction } from "lucide-react";
import { useLocation } from "react-router";
import { titleForPath } from "@/app/nav";

/** Stand-in for navigation targets whose modules are built later. */
export function ComingSoonPage() {
  const { pathname } = useLocation();
  return (
    <section className="mx-auto flex w-full max-w-[560px] flex-col items-center gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-section text-center shadow-card">
      <Construction className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />
      <h1 className="font-headline text-headline-md">{titleForPath(pathname)}</h1>
      <p className="text-body-md text-on-surface-muted">This area is not built yet. It arrives with its own module.</p>
    </section>
  );
}
