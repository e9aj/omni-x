import { invoke } from "@tauri-apps/api/core";

export type ReviewedJsonKind = "goal-outline" | "diagnostics" | "screen-checkpoint" | "backup-plan" | "migration-plan";

/** Save through the owned native new-file dialogue. False means the owner cancelled. */
export function saveReviewedJson(kind: ReviewedJsonKind, json: string): Promise<boolean> {
  return invoke<boolean>("save_reviewed_json", { kind, json });
}
