type Version = { core: bigint[]; prerelease: string[] };

/** Parse SemVer conservatively. Unsupported versions remain incomparable. */
function parseVersion(value: unknown): Version | null {
  if (typeof value !== "string" || value.length > 128) return null;
  const match = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$/.exec(value);
  if (!match || match[0] !== value) return null;
  const prerelease = match[4]?.split(".") ?? [];
  if (prerelease.some((part) => /^\d+$/.test(part) && part.length > 1 && part.startsWith("0"))) return null;
  return { core: match.slice(1, 4).map((part) => BigInt(part)), prerelease };
}

export type UpdateVersionRelation = "newer" | "same" | "older" | "unknown";

/** Relative version precedence only. It cannot establish release freshness. */
export function compareUpdateVersion(candidate: unknown, installed: unknown): UpdateVersionRelation {
  const left = parseVersion(candidate), right = parseVersion(installed);
  if (!left || !right) return "unknown";
  for (let index = 0; index < 3; index++) {
    if (left.core[index] !== right.core[index]) return left.core[index] > right.core[index] ? "newer" : "older";
  }
  if (!left.prerelease.length || !right.prerelease.length) {
    return left.prerelease.length === right.prerelease.length ? "same" : left.prerelease.length ? "older" : "newer";
  }
  for (let index = 0; index < Math.max(left.prerelease.length, right.prerelease.length); index++) {
    const a = left.prerelease[index], b = right.prerelease[index];
    if (a === b) continue;
    if (a === undefined || b === undefined) return a === undefined ? "older" : "newer";
    const aNumeric = /^\d+$/.test(a), bNumeric = /^\d+$/.test(b);
    if (aNumeric && bNumeric) return BigInt(a) > BigInt(b) ? "newer" : "older";
    if (aNumeric !== bNumeric) return aNumeric ? "older" : "newer";
    return a > b ? "newer" : "older";
  }
  return "same";
}
