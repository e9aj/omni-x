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
