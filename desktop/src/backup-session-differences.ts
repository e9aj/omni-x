export type SessionDifferences = {
  archive_sha256: string; current_sha256: string;
  counts: { current_only: number; recovered_only: number; different: number; same: number };
  changes: { state: "current_only" | "recovered_only" | "different"; current_title: string | null; recovered_title: string | null }[];
  offset: number; next_offset: number | null; writes_performed: false;
};

const digest = /^[a-f0-9]{64}$/;
const count = (value: unknown, max: number): value is number =>
  Number.isSafeInteger(value) && (value as number) >= 0 && (value as number) <= max;
const title = (value: unknown): value is string | null => value === null ||
  (typeof value === "string" && value.length > 0 && Array.from(value).length <= 160 && !/[\p{C}\p{Zl}\p{Zp}]/u.test(value));

export function parseSessionDifferences(raw: unknown, offset: number,
  binding?: Pick<SessionDifferences, "archive_sha256" | "current_sha256">): SessionDifferences {
  const fail = (): never => { throw new Error("Invalid session comparison."); };
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fail();
  const result = raw as SessionDifferences;
  if (!digest.test(result.archive_sha256) || !digest.test(result.current_sha256) || result.writes_performed !== false ||
      !count(offset, 200_000) || offset % 50 || result.offset !== offset ||
      (binding && (result.archive_sha256 !== binding.archive_sha256 || result.current_sha256 !== binding.current_sha256)) ||
      !result.counts || !["current_only", "recovered_only", "different", "same"].every(key =>
        count(result.counts[key as keyof typeof result.counts], 100_000)) ||
      !Array.isArray(result.changes) || result.changes.length > 50) return fail();
  const total = result.counts.current_only + result.counts.recovered_only + result.counts.different;
  if (total + result.counts.same > 200_000 || offset > total ||
      result.next_offset !== (offset + 50 < total ? offset + 50 : null) ||
      result.changes.length !== Math.min(50, total - offset) ||
      result.changes.some(row => !row || !["current_only", "recovered_only", "different"].includes(row.state) ||
        !title(row.current_title) || !title(row.recovered_title) ||
        (row.state === "current_only" && row.recovered_title !== null) ||
        (row.state === "recovered_only" && row.current_title !== null))) return fail();
  return result;
}
