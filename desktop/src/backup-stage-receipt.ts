export type BackupStageReceipt = {
  stage_verified: true;
  live_cutover_supported: false;
  writes_confined_to_new_stage: true;
};

/** Accept only the complete receipt emitted after archive-to-stage verification. */
export function requireBackupStageReceipt(value: unknown): BackupStageReceipt {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("Recovery stage receipt is invalid.");
  }
  const receipt = value as Record<string, unknown>;
  if (Object.keys(receipt).sort().join(",") !==
      "live_cutover_supported,stage_verified,writes_confined_to_new_stage" ||
      receipt.stage_verified !== true || receipt.live_cutover_supported !== false ||
      receipt.writes_confined_to_new_stage !== true) {
    throw new Error("Recovery stage was not verified with the expected safeguards.");
  }
  return receipt as BackupStageReceipt;
}
