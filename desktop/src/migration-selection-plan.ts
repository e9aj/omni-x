import { updateMigrationBatchSelection, type MigrationBatchItem } from "./migration-batch.ts";

export const MIGRATION_SELECTION_PLAN_KEY = "omnix-migration-selection-plan-v1";
export type MigrationSelectionPlan = { version: 1; source_sha256: string; folder: string; positions: number[] };
type PlanStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
const digest = /^[a-f0-9]{64}$/;
const folderPattern = /^[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*$/;

export function validateMigrationSelectionPlan(value: unknown): MigrationSelectionPlan {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("The saved selection plan is invalid.");
  const plan = value as MigrationSelectionPlan;
  if (Object.keys(plan).sort().join(",") !== "folder,positions,source_sha256,version" || plan.version !== 1 ||
      typeof plan.source_sha256 !== "string" || !digest.test(plan.source_sha256) ||
      typeof plan.folder !== "string" || plan.folder.length > 360 || !folderPattern.test(plan.folder) ||
      !Array.isArray(plan.positions) || !plan.positions.length || plan.positions.length > 10 ||
      !plan.positions.every((position, index) => Number.isSafeInteger(position) && position >= 0 && position < 10000 &&
        (index === 0 || position > plan.positions[index - 1]))) throw new Error("The saved selection plan is invalid.");
  return { version: 1, source_sha256: plan.source_sha256, folder: plan.folder, positions: [...plan.positions] };
}

const validatePlan = validateMigrationSelectionPlan;

export function readMigrationSelectionPlan(store: PlanStorage): MigrationSelectionPlan | null {
  const raw = store.getItem(MIGRATION_SELECTION_PLAN_KEY);
  if (raw === null) return null;
  if (raw.length > 2048) throw new Error("The saved selection plan is invalid.");
  return validatePlan(JSON.parse(raw));
}

export function makeMigrationSelectionPlan(source: string, folder: string, items: MigrationBatchItem[]): MigrationSelectionPlan {
  if (!Array.isArray(items) || items.some((item) => item.source_sha256 !== source)) throw new Error("Selection source changed.");
  const positions = items.map((item) => {
    const match = /^.+@(0|[1-9]\d*)$/.exec(item.id);
    return match ? Number(match[1]) : -1;
  }).sort((a, b) => a - b);
  return validatePlan({ version: 1, source_sha256: source, folder: folder.trim().replaceAll("\\", "/"), positions });
}

export function writeMigrationSelectionPlan(store: PlanStorage, plan: MigrationSelectionPlan): void {
  store.setItem(MIGRATION_SELECTION_PLAN_KEY, JSON.stringify(validatePlan(plan)));
}

/** Reconstruct selections from fresh bounded pages. Review receipts are never restored. */
export async function restoreMigrationSelectionPlan(plan: MigrationSelectionPlan, source: string,
  readPage: (offset: number) => Promise<unknown>): Promise<MigrationBatchItem[]> {
  const checked = validatePlan(plan);
  if (source !== checked.source_sha256) throw new Error("Inspect the exact saved export before restoring this plan.");
  const offsets = [...new Set(checked.positions.map((position) => Math.floor(position / 200) * 200))];
  let selected: MigrationBatchItem[] = [];
  for (const offset of offsets) {
    const value = await readPage(offset);
    if (!value || typeof value !== "object") throw new Error("The export page could not be verified.");
    const page = value as { source_sha256?: string; offset?: number; total_conversations?: number; conversations?: unknown[] };
    if (page.source_sha256 !== source || page.offset !== offset || !Number.isSafeInteger(page.total_conversations) ||
        page.total_conversations! < 0 || page.total_conversations! > 10000 || !Array.isArray(page.conversations) || page.conversations.length > 200) {
      throw new Error("The export page could not be verified.");
    }
    const seen = new Set<number>();
    for (const raw of page.conversations) {
      if (!raw || typeof raw !== "object") throw new Error("The export page could not be verified.");
      const item = raw as Omit<MigrationBatchItem, "source_sha256">;
      const match = typeof item.id === "string" ? /^.+@(0|[1-9]\d*)$/.exec(item.id) : null;
      const position = match ? Number(match[1]) : -1;
      if (!Number.isSafeInteger(position) || position < offset || position >= Math.min(offset + 200, page.total_conversations!) ||
          seen.has(position) || typeof item.title !== "string" || item.title.length > 200 ||
          typeof item.preview !== "string" || item.preview.length > 400 || !Number.isInteger(item.message_count) ||
          item.message_count < 1 || item.message_count > 100 || typeof item.preview_truncated !== "boolean" ||
          typeof item.import_truncated !== "boolean") throw new Error("The export page could not be verified.");
      seen.add(position);
      if (checked.positions.includes(position)) selected = updateMigrationBatchSelection(selected, item, source, true);
    }
  }
  if (selected.length !== checked.positions.length) throw new Error("A saved selection is no longer available in this export.");
  return selected;
}
