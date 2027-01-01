import { minorToInput, parseUsdToMinor } from "@/features/startups/money";
import { LIMITS } from "./constants";
import { schemaProblem } from "./schema";
import type { Category, Delivery, Hosted, ListingInput, ObjectSchema, Sample, SellerListing } from "./types";

/** What the listing editor holds: text for everything typed. */
export type Draft = {
  title: string;
  category: Category;
  delivery: Delivery;
  description: string;
  price: string;
  fee: string;
  inputs: string;
  outputs: string;
  samples: Sample[];
  hosted: Omit<Hosted, "max_tokens_per_run"> & { tokens: string };
  /** A package uploaded since the listing was loaded. */
  upload: { id: string; filename: string } | null;
};
export type DraftErrors = Partial<Record<"title" | "price" | "fee" | "inputs" | "outputs" | "prompt" | "tokens", string>>;

const show = (schema: ObjectSchema | null | undefined) => (schema ? JSON.stringify(schema, null, 2) : "");
const INPUTS: ObjectSchema = { type: "object", properties: { topic: { type: "string", title: "Topic", description: "What should it be about?", maxLength: 500 } }, required: ["topic"] };
const OUTPUTS: ObjectSchema = { type: "object", properties: { result: { type: "string", title: "Result" } }, required: ["result"] };

export const toDraft = (l?: SellerListing): Draft => ({
  title: l?.title ?? "",
  category: l?.category ?? "content_generation",
  delivery: l?.delivery ?? "hosted",
  description: l?.description ?? "",
  price: l ? minorToInput(l.price_minor) : "0.00",
  fee: l ? minorToInput(l.per_run_fee_minor) : "0.00",
  inputs: l ? show(l.inputs_schema) : show(INPUTS),
  outputs: l ? show(l.outputs_schema) : show(OUTPUTS),
  samples: l?.sample_results ?? [],
  hosted: { system_prompt: l?.hosted?.system_prompt ?? "", tools: l?.hosted?.tools ?? [], model: l?.hosted?.model ?? "standard", tokens: String(l?.hosted?.max_tokens_per_run ?? 2000) },
  upload: null,
});

/** "0" and an empty field are free; `parseUsdToMinor` itself refuses 0. */
const cents = (text: string) => (/^\$?0*(\.0{0,2})?$/.test(text.trim()) ? 0 : parseUsdToMinor(text));

/** Checks what can be checked while typing. A draft may be unfinished, so an empty schema or prompt is left out, not refused. */
export function readDraft(d: Draft): { body: ListingInput; errors: DraftErrors } {
  const errors: DraftErrors = {};
  const title = d.title.trim();
  if (title.length < LIMITS.titleMin) errors.title = `Enter at least ${LIMITS.titleMin} characters.`;
  const price = cents(d.price);
  if (price === null || price > LIMITS.price || (price > 0 && price < LIMITS.priceMin)) errors.price = "Enter 0, or $5.00 to $10,000.00.";
  const hosted = d.delivery === "hosted";
  const fee = hosted ? cents(d.fee) : 0;
  if (fee === null || fee > LIMITS.fee || (fee > 0 && fee < LIMITS.feeMin)) errors.fee = "Enter 0, or $0.10 to $1,000.00.";
  for (const key of ["inputs", "outputs"] as const) {
    const problem = d[key].trim() ? schemaProblem(d[key]) : null;
    if (problem) errors[key] = problem;
  }
  const body: ListingInput = {
    title,
    category: d.category,
    delivery: d.delivery,
    description: d.description.trim(),
    price_minor: price ?? 0,
    per_run_fee_minor: fee ?? 0,
    sample_results: d.samples.map((s) => ({ ...(s.text?.trim() ? { text: s.text.trim() } : {}), ...(s.image_document ? { image_document: s.image_document } : {}) })).filter((s) => Object.keys(s).length > 0),
  };
  if (d.inputs.trim() && !errors.inputs) body.inputs_schema = JSON.parse(d.inputs) as ObjectSchema;
  if (d.outputs.trim() && !errors.outputs) body.outputs_schema = JSON.parse(d.outputs) as ObjectSchema;
  const prompt = d.hosted.system_prompt.trim();
  if (hosted && prompt) {
    const tokens = Number(d.hosted.tokens);
    if (prompt.length < LIMITS.promptMin) errors.prompt = `Enter at least ${LIMITS.promptMin} characters.`;
    if (!Number.isInteger(tokens) || tokens < LIMITS.tokensMin || tokens > LIMITS.tokens) errors.tokens = `Enter a whole number from ${LIMITS.tokensMin} to ${LIMITS.tokens}.`;
    body.hosted = { system_prompt: prompt, tools: d.hosted.tools, model: d.hosted.model, max_tokens_per_run: tokens };
  }
  if (!hosted && d.upload) body.package_document = d.upload.id;
  return { body, errors };
}
