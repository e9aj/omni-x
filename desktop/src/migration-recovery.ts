const sourceDigest = /^[a-f0-9]{64}$/;

/** A failed page read suspends review actions without discarding in-window receipts. */
export function migrationReviewAllowed(sourceSha256: string, sourceVerified: boolean, receiptSha256: string): boolean {
  return sourceVerified && sourceDigest.test(sourceSha256) && receiptSha256 === sourceSha256;
}

/** Only the exact same export can recover the earlier selected review state. */
export function reconcileMigrationReinspection(previousSha256: string, returnedSha256: string, selectedId: string,
  pageIds: string[]): { retainReviews: boolean; selection: string } {
  if (!sourceDigest.test(returnedSha256) || !Array.isArray(pageIds) || pageIds.some((id) => typeof id !== "string")) {
    throw new Error("The reinspection response is invalid.");
  }
  const retainReviews = sourceDigest.test(previousSha256) && previousSha256 === returnedSha256;
  return { retainReviews, selection: retainReviews && pageIds.includes(selectedId) ? selectedId : pageIds[0] ?? "" };
}
