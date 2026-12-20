export type SkillLifecycleEntry = {
  id: number; event: "revision-activated" | "revision-rolled-back"; created: number;
  revision_name: string; revision_sha256: string; source_name: string; source_sha256: string;
  lineage_event_id: number; review_sha256: string; source_enabled?: boolean;
};
export type SkillLifecyclePage = {
  name: string; before: number | null; entries: SkillLifecycleEntry[]; more: boolean; next_before: number | null;
};
const namePattern = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const digestPattern = /^[a-f0-9]{64}$/;
const nameValid = (value: unknown): value is string => typeof value === "string" && value.length <= 64 && namePattern.test(value);
const digestValid = (value: unknown): value is string => typeof value === "string" && digestPattern.test(value);
const idValid = (value: unknown): value is number => Number.isSafeInteger(value) && Number(value) > 0;

export function requireSkillLifecyclePage(value: unknown, name: string, before: number | null = null): SkillLifecyclePage {
  if (!nameValid(name) || (before !== null && !idValid(before)) || !value || typeof value !== "object") {
    throw new Error("Skill lifecycle history is unavailable.");
  }
  const page = value as SkillLifecyclePage;
  if (page.name !== name || page.before !== before || typeof page.more !== "boolean" || !Array.isArray(page.entries) ||
      page.entries.length > 20 || (page.more && page.entries.length !== 20) ||
      !page.entries.every((entry, index) => entry && idValid(entry.id) &&
        (index ? entry.id < page.entries[index - 1].id : before === null || entry.id < before) &&
        (entry.event === "revision-activated" || entry.event === "revision-rolled-back") &&
        (entry.event === "revision-rolled-back" ? typeof entry.source_enabled === "boolean" : entry.source_enabled === undefined) &&
        nameValid(entry.source_name) && nameValid(entry.revision_name) && entry.source_name !== entry.revision_name &&
        (name === entry.source_name || name === entry.revision_name) && digestValid(entry.source_sha256) &&
        digestValid(entry.revision_sha256) && digestValid(entry.review_sha256) && idValid(entry.lineage_event_id) &&
        entry.lineage_event_id < entry.id && Number.isFinite(entry.created) && entry.created > 0 && entry.created <= 253402300799) ||
      page.next_before !== (page.more ? page.entries.at(-1)?.id : null)) {
    throw new Error("Skill lifecycle history does not match the requested skill or page.");
  }
  return page;
}
