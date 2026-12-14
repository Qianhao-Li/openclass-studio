import type { SourceIngestionRecord } from "../types";


export type SourceReceipt = {
  import_request_id: string;
  kind: "file" | "link";
  state: "missing" | "queued" | "running" | "failed" | "needs_check" | "linked" | "cancelled" | "removed";
  attempt: number;
  poll_after_ms?: number;
  error_status?: number;
  source?: SourceIngestionRecord;
};

type Lookup = (id: string) => Promise<SourceReceipt>;

export async function resolveImport(
  result: SourceIngestionRecord | SourceReceipt,
  id: string | undefined,
  lookup: Lookup,
  signal?: AbortSignal,
): Promise<SourceIngestionRecord> {
  if ("id" in result && result.id) return result;
  if (!id) throw new Error("Check the import result before trying again.");
  let receipt = result as SourceReceipt;
  for (;;) {
    signal?.throwIfAborted();
    if (receipt.import_request_id !== id) break;
    if (receipt.state === "linked" && receipt.source?.id) return receipt.source;
    if (receipt.state === "failed") {
      throw new Error(`Source import failed with ${receipt.error_status ?? 500}`);
    }
    if (receipt.state === "cancelled" || receipt.state === "removed") {
      throw new Error("The import was cancelled or removed.");
    }
    if (!["running", "queued"].includes(receipt.state)) break;
    await new Promise(resolve => setTimeout(resolve, Math.min(5000, Math.max(300, receipt.poll_after_ms ?? 800))));
    signal?.throwIfAborted();
    receipt = await lookup(id);
  }
  throw new Error("Check the import result before trying again.");
}
