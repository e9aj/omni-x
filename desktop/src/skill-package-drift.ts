type FileEntry = { path: string; type: "file"; size: number; mode: number; sha256: string };
type DirectoryEntry = { path: string; type: "directory" };
type Entry = FileEntry | DirectoryEntry;
type Change = { path: string; kind: "added" | "removed" | "changed"; previous: Entry | null; current: Entry | null };
export type SkillPackageDrift = { status: "unavailable" | "unchanged" | "changed"; previous_sha256: string | null;
  current_sha256: string; changes: Change[] };
const digest = (v: unknown): v is string => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
const path = (v: unknown): v is string => typeof v === "string" && v.length > 0 && v.length <= 500 &&
  !/[\\:\0]/.test(v) && v.split("/").every(part => !!part && part !== "." && part !== "..");
const keys = (v: object, expected: string[]) => Object.keys(v).length === expected.length && expected.every(k => Object.hasOwn(v, k));
function entry(v: unknown, expected: string): v is Entry {
  if (!v || typeof v !== "object") return false;
  const e = v as FileEntry | DirectoryEntry;
  if (e.path !== expected) return false;
  if (e.type === "directory") return keys(e, ["path", "type"]);
  return e.type === "file" && keys(e, ["path", "type", "size", "mode", "sha256"]) && digest(e.sha256) &&
    Number.isSafeInteger(e.size) && e.size >= 0 && e.size <= 2_000_000 &&
    Number.isSafeInteger(e.mode) && e.mode >= 0 && e.mode <= 0o7777;
}
export function parseSkillPackageDrift(value: unknown, currentDigest: string): SkillPackageDrift | undefined {
  if (!value || typeof value !== "object" || !digest(currentDigest)) return undefined;
  const d = value as SkillPackageDrift;
  if (!keys(d, ["status", "previous_sha256", "current_sha256", "changes"]) || d.current_sha256 !== currentDigest ||
      !Array.isArray(d.changes) || d.changes.length > 512) return undefined;
  if (d.status === "unavailable") return d.previous_sha256 === null && !d.changes.length ? d : undefined;
  if (!digest(d.previous_sha256) || (d.status !== "changed" && d.status !== "unchanged") ||
      (d.status === "unchanged") !== (d.changes.length === 0) ||
      (d.previous_sha256 === currentDigest) !== (d.status === "unchanged")) return undefined;
  const seen = new Set<string>();
  for (const c of d.changes) {
    if (!c || typeof c !== "object" || !keys(c, ["path", "kind", "previous", "current"]) || !path(c.path) || seen.has(c.path) ||
        (c.previous !== null && !entry(c.previous, c.path)) || (c.current !== null && !entry(c.current, c.path)) ||
        (c.kind === "added" ? c.previous !== null || c.current === null :
          c.kind === "removed" ? c.previous === null || c.current !== null :
          c.kind === "changed" ? c.previous === null || c.current === null : true)) return undefined;
    seen.add(c.path);
  }
  return d;
}
