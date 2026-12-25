import { cn } from "@/lib/cn";
import { STATUS_LABEL, STATUS_TONE } from "../constants";
import type { StartupStatus } from "../types";

export function StatusBadge({ status }: { status: StartupStatus }) {
  return <span className={cn("inline-flex shrink-0 items-center whitespace-nowrap rounded-full border border-outline-variant/40 px-2.5 py-0.5 font-label text-label-sm leading-none", STATUS_TONE[status])}>{STATUS_LABEL[status]}</span>;
}
