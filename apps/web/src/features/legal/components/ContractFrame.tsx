import type { ReactNode } from "react";
import { Link } from "react-router";

/** Heading and way back for the pages that belong to one contract. */
export function ContractFrame({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-gutter-lg">
      <div className="flex flex-wrap items-center gap-gutter-md">
        <Link to={`/contracts/${id}`} className="font-label text-label-md text-primary hover:underline">← Contract</Link>
        <h1 className="font-title text-title-md">{title}</h1>
      </div>
      {children}
    </div>
  );
}
