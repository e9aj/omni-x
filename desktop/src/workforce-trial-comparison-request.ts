/** Bind async evidence reads to the exact proposal context currently on screen. */
export function trialComparisonRequestKey(proposalId: string, trialId?: string, appliedRevision?: string): string {
  return JSON.stringify([proposalId, trialId ?? null, appliedRevision ?? null]);
}

export function trialComparisonRequestIsCurrent(ticket: number, generation: number,
  requestedKey: string, currentKey: string): boolean {
  return Number.isSafeInteger(ticket) && ticket > 0 && ticket === generation &&
    typeof requestedKey === "string" && requestedKey === currentKey;
}
