export type MigrationBatchItem = {
  id: string;
  title: string;
  preview: string;
  message_count: number;
  preview_truncated: boolean;
  import_truncated: boolean;
  source_sha256: string;
};

export type MigrationBatchPlan = {
  conversation_id: string;
  title: string;
  message_count: number;
  destination: string;
};

export type MigrationReviewReceipt = {
  conversation_id: string;
  source_sha256: string;
  message_count: number;
  import_truncated: boolean;
  content_sha256: string;
};

export type ReviewedMigrationImport = { conversation_id: string; destination: string; reviewed_sha256: string };

const sourceHash = /^[a-f0-9]{64}$/;
const folderPath = /^[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*$/;

function exportPosition(id: string): number {
  const match = /^.+@(0|[1-9]\d*)$/.exec(id);
  const position = match ? Number(match[1]) : -1;
  if (!Number.isSafeInteger(position) || position < 0 || position >= 10_000) throw new Error("Selected conversation position is invalid.");
  return position;
}

export function updateMigrationBatchSelection(
  selected: MigrationBatchItem[],
  item: Omit<MigrationBatchItem, "source_sha256">,
  inspectedSourceHash: string,
  checked: boolean,
): MigrationBatchItem[] {
  if (!sourceHash.test(inspectedSourceHash)) throw new Error("Inspect the export before selecting conversations.");
  if (!checked) return selected.filter((entry) => entry.id !== item.id);
  exportPosition(item.id);
  if (selected.some((entry) => entry.id === item.id)) return selected;
  if (selected.length >= 10) throw new Error("Select at most 10 conversations per batch.");
  if (selected.some((entry) => entry.source_sha256 !== inspectedSourceHash)) throw new Error("Export changed. Inspect it again before importing.");
  return [...selected, { ...item, source_sha256: inspectedSourceHash }];
}

export function planMigrationBatch(folderInput: string, inspectedSourceHash: string, selected: MigrationBatchItem[]): MigrationBatchPlan[] {
  const folder = folderInput.trim().replaceAll("\\", "/");
  if (!sourceHash.test(inspectedSourceHash) || !folderPath.test(folder) || folder.length > 360 || selected.length < 1 || selected.length > 10) return [];
  const positions = new Set<number>();
  const ids = new Set<string>();
  if (selected.some((item) => {
    const position = /^.+@(0|[1-9]\d*)$/.exec(item.id)?.[1];
    return position === undefined || !Number.isSafeInteger(Number(position)) || Number(position) >= 10_000;
  })) return [];
  const ordered = [...selected].sort((left, right) => exportPosition(left.id) - exportPosition(right.id));
  for (const item of ordered) {
    const position = exportPosition(item.id);
    if (item.source_sha256 !== inspectedSourceHash || ids.has(item.id) || positions.has(position) || typeof item.title !== "string" || item.title.length > 200 || !Number.isInteger(item.message_count) || item.message_count < 1 || item.message_count > 100) return [];
    ids.add(item.id);
    positions.add(position);
  }
  return ordered.map((item) => ({
    conversation_id: item.id,
    title: item.title,
    message_count: item.message_count,
    destination: `${folder}/conversation-${String(exportPosition(item.id) + 1).padStart(3, "0")}.md`,
  }));
}

export async function noteDigest(content: string): Promise<string> {
  if (!globalThis.crypto?.subtle) throw new Error("Local review hashing is unavailable. No import was made.");
  const digest = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(content));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export async function markMigrationConversationReviewed(
  receipts: MigrationReviewReceipt[],
  selected: MigrationBatchItem,
  review: Omit<MigrationReviewReceipt, "content_sha256"> & { content: string },
): Promise<MigrationReviewReceipt[]> {
  if (!sourceHash.test(selected.source_sha256) || review.conversation_id !== selected.id || review.source_sha256 !== selected.source_sha256 || review.message_count !== selected.message_count || review.import_truncated !== selected.import_truncated || !review.content || review.content.length > 500_000) {
    throw new Error("The full note review does not match this selected conversation.");
  }
  const receipt: MigrationReviewReceipt = {
    conversation_id: selected.id,
    source_sha256: selected.source_sha256,
    message_count: selected.message_count,
    import_truncated: selected.import_truncated,
    content_sha256: await noteDigest(review.content),
  };
  return [...receipts.filter((item) => item.conversation_id !== selected.id), receipt];
}

export async function verifyImportedMigrationNote(
  receipt: MigrationReviewReceipt,
  readback: { content: string } | null,
  size: number,
): Promise<void> {
  if (!sourceHash.test(receipt.content_sha256) || !readback || typeof readback.content !== "string" ||
      !readback.content || readback.content.length > 500_000 || !Number.isInteger(size) ||
      size < 1 || size > 5_000_000 || new TextEncoder().encode(readback.content).length !== size ||
      await noteDigest(readback.content) !== receipt.content_sha256) {
    throw new Error("The created Brain note did not match the exact reviewed text. Inspect Brain before retrying.");
  }
}

export function reviewedMigrationSelectionCount(selected: MigrationBatchItem[], receipts: MigrationReviewReceipt[], inspectedSourceHash: string): number {
  if (!sourceHash.test(inspectedSourceHash)) return 0;
  return selected.filter((item) => item.source_sha256 === inspectedSourceHash && receipts.some((receipt) =>
    receipt.conversation_id === item.id && receipt.source_sha256 === inspectedSourceHash && receipt.message_count === item.message_count && receipt.import_truncated === item.import_truncated && sourceHash.test(receipt.content_sha256),
  )).length;
}

/** Bind each intended create-only destination to the exact full note reviewed in this window. */
export function reviewedMigrationImports(planned: MigrationBatchPlan[], selected: MigrationBatchItem[],
                                         receipts: MigrationReviewReceipt[], source: string): ReviewedMigrationImport[] {
  if (!sourceHash.test(source) || planned.length < 1 || planned.length > 10 ||
      planned.length !== selected.length || reviewedMigrationSelectionCount(selected, receipts, source) !== planned.length) {
    throw new Error("Review every selected full note before importing. No create was attempted.");
  }
  return planned.map((plan) => {
    const item = selected.find((entry) => entry.id === plan.conversation_id);
    const receipt = receipts.find((entry) => entry.conversation_id === plan.conversation_id);
    if (!item || !receipt || item.message_count !== plan.message_count ||
        receipt.message_count !== plan.message_count || receipt.source_sha256 !== source ||
        !sourceHash.test(receipt.content_sha256)) {
      throw new Error("The reviewed note receipt no longer matches this selection. No create was attempted.");
    }
    return { conversation_id: plan.conversation_id, destination: plan.destination,
      reviewed_sha256: receipt.content_sha256 };
  });
}
