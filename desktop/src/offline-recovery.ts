export type RecoveryCheckResult = "connected" | "unavailable" | "unknown";

/** Only an explicit authenticated health response establishes connectivity. */
export function classifyRecoveryCheck(connected: unknown): RecoveryCheckResult {
  return connected === true ? "connected" : connected === false ? "unavailable" : "unknown";
}

export function recoveryGuidance(result: RecoveryCheckResult): string {
  if (result === "connected") return "The local runtime responded. Review your draft and any queued work before continuing.";
  if (result === "unavailable") return "The local runtime did not respond. Keep this window open to preserve unsent drafts, then retry when ready.";
  return "The connection check did not return a current result. Try again when ready.";
}
