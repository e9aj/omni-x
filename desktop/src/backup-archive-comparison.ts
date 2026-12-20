export type ArchiveComparison = {
  sha256_a: string; sha256_b: string; database_bytes_equal: boolean;
  counts: { only_a: number; only_b: number; different: number; same: number };
  changes: { path: string; state: "only_a" | "only_b" | "different"; bytes_a: number | null; bytes_b: number | null }[];
  offset: number; next_offset: number | null; writes_performed: false;
};

const digest = /^[a-f0-9]{64}$/;
const count = (value: unknown, maximum: number): value is number =>
  Number.isSafeInteger(value) && (value as number) >= 0 && (value as number) <= maximum;

export function parseArchiveComparison(raw: unknown, offset: number, fingerprints?: Pick<ArchiveComparison, "sha256_a" | "sha256_b">): ArchiveComparison {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid comparison.");
  const result = raw as ArchiveComparison;
  if (!digest.test(result.sha256_a) || !digest.test(result.sha256_b) || result.writes_performed !== false ||
      typeof result.database_bytes_equal !== "boolean" || result.offset !== offset || !count(offset, 2000) || offset % 50 ||
      (fingerprints && (result.sha256_a !== fingerprints.sha256_a || result.sha256_b !== fingerprints.sha256_b)) ||
      !result.counts || !["only_a", "only_b", "different", "same"].every(key =>
        count(result.counts[key as keyof typeof result.counts], 1000)) || !Array.isArray(result.changes) ||
      result.changes.length > 50 || result.changes.some(item => !item || typeof item.path !== "string" ||
        !item.path.length || item.path.length > 400 || !["only_a", "only_b", "different"].includes(item.state) ||
        (item.state === "only_b" ? item.bytes_a !== null : !count(item.bytes_a, 500_000)) ||
        (item.state === "only_a" ? item.bytes_b !== null : !count(item.bytes_b, 500_000)))) {
    throw new Error("Invalid comparison.");
  }
  const total = result.counts.only_a + result.counts.only_b + result.counts.different;
  const expectedNext = offset + 50 < total ? offset + 50 : null;
  if (total + result.counts.same > 2000 || offset > total || result.next_offset !== expectedNext ||
      result.changes.length !== Math.min(50, total - offset) ||
      new Set(result.changes.map(item => item.path)).size !== result.changes.length) throw new Error("Invalid comparison page.");
  return result;
}
