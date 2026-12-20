export type SkillRevisionEvent = {
  id: number; name: string; source_name: string; source_sha256: string; revision_sha256: string; created: number;
};
export type SkillRevisionHistory = { name: string; before: number | null; entries: SkillRevisionEvent[]; more: boolean; next_before: number | null };
const namePattern = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const digestPattern = /^[a-f0-9]{64}$/;
const validName = (name: unknown): name is string => typeof name === "string" && name.length <= 64 && namePattern.test(name);
const validCursor = (value: unknown): value is number => Number.isSafeInteger(value) && Number(value) > 0;

export function requireSkillRevisionHistory(value: unknown, name: string, before: number | null = null): SkillRevisionHistory {
  if (!validName(name) || (before !== null && !validCursor(before)) || !value || typeof value !== "object") throw new Error("Skill history is unavailable.");
  const history = value as SkillRevisionHistory;
  if (history.name !== name || history.before !== before || typeof history.more !== "boolean" || !Array.isArray(history.entries) ||
      history.entries.length > 20 || (history.more && history.entries.length !== 20) ||
      !history.entries.every((entry, index) => entry && validCursor(entry.id) &&
        (index ? entry.id < history.entries[index - 1].id : before === null || entry.id < before) &&
        validName(entry.name) && validName(entry.source_name) && entry.name !== entry.source_name &&
        (entry.name === name || entry.source_name === name) &&
        typeof entry.source_sha256 === "string" && digestPattern.test(entry.source_sha256) &&
        typeof entry.revision_sha256 === "string" && digestPattern.test(entry.revision_sha256) &&
        Number.isFinite(entry.created) && entry.created > 0 && entry.created <= 253402300799) ||
      history.next_before !== (history.more ? history.entries.at(-1)?.id : null)) {
    throw new Error("Skill history does not match the requested skill or page.");
  }
  return history;
}

export function requireRetainedSkillVersion(value: unknown, name: string, digest: string): { name: string; sha256: string; content: string } {
  if (!validName(name) || !digestPattern.test(digest) || !value || typeof value !== "object") throw new Error("The retained version is unavailable.");
  const item = value as { name: string; sha256: string; content: string; manifest?: { files?: Array<{ path: string; type: string }> } };
  if (item.name !== name || item.sha256 !== digest || typeof item.content !== "string" || item.content.length > 15300 ||
      !item.content.startsWith(`---\nname: ${name}\ndescription: `) || !Array.isArray(item.manifest?.files) ||
      item.manifest.files.length !== 1 || item.manifest.files[0].path !== "SKILL.md" || item.manifest.files[0].type !== "file") {
    throw new Error("The retained skill changed or is not an instruction-only draft. Review its current package separately.");
  }
  return { name: item.name, sha256: item.sha256, content: item.content };
}
