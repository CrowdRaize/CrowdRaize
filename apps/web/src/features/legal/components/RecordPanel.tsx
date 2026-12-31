import { formatDate } from "@/features/platform/format";
import { useDealRecord } from "../hooks";

/** The permanent record made when both have signed. Contracts signed before records existed have none. */
export function RecordPanel({ contractId }: { contractId: string }) {
  const { data } = useDealRecord(contractId);
  if (!data) return null;
  return (
    <section aria-label="Deal record" className="flex flex-col gap-gutter-xs rounded border border-outline-variant bg-surface p-gutter-md text-body-sm">
      <h2 className="font-title text-title-sm">Deal record</h2>
      <p className="text-on-surface-muted">Saved on {formatDate(data.created_at)} for draft v{data.contract_version}. It cannot be changed.</p>
      <ul>
        {data.signatures.map((row) => (
          <li key={row.party}>
            <span className="capitalize">{row.party}</span> signed{row.signed_at ? ` on ${formatDate(row.signed_at)}` : ""}
          </li>
        ))}
      </ul>
      <p className="font-label text-label-sm text-on-surface-muted">Fingerprint of the signed PDF (SHA-256)</p>
      <p className="break-all font-mono text-mono-md">{data.signed_pdf_sha256}</p>
    </section>
  );
}
