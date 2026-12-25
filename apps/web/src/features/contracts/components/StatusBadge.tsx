import { cn } from "@/lib/cn";
import { STATUS_LABEL, STATUS_TONE } from "../constants";
import type { ContractStatus } from "../types";

export function ContractStatusBadge({ status }: { status: ContractStatus }) {
  return <span className={cn("inline-flex items-center rounded-full px-2.5 py-0.5 font-label text-label-sm", STATUS_TONE[status])}>{STATUS_LABEL[status]}</span>;
}
