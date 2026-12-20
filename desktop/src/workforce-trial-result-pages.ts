export const TRIAL_RESULT_PAGE_SIZE = 2000;
export type TrialSide = "baseline" | "candidate";
export type TrialResultPage = { snapshot_sha256: string; side: TrialSide; offset: number; text: string;
  total_characters: number; next_offset: number | null };

/** Python offsets count Unicode code points. Reject gaps and mismatched snapshots. */
export function checkedTrialResultPage(p: TrialResultPage, snapshot: string, side: TrialSide, offset: number, length: number): TrialResultPage {
  const size = typeof p.text === "string" ? Array.from(p.text).length : 0;
  const end = offset + size;
  if (p.snapshot_sha256 !== snapshot || p.side !== side || p.offset !== offset || p.total_characters !== length ||
      size < 1 || size > TRIAL_RESULT_PAGE_SIZE || end > length ||
      (end < length ? p.next_offset !== end || size !== TRIAL_RESULT_PAGE_SIZE : p.next_offset !== null)) {
    throw new Error("The saved result changed or could not be verified.");
  }
  return p;
}
