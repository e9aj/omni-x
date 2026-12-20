import { compareSkillRevision } from "./skill-revision-comparison";
import type { ImportedSkillRevision } from "./skill-imported-revision";

export type SelectedSkillRevision = { name: string; description: string; instructions: string };
type Part = { kind: "same"; lines: string[] } | { kind: "change"; index: number; before: string[]; after: string[] };

/** Group adjacent instruction edits so the owner can choose complete changes. */
export function skillImportParts(review: ImportedSkillRevision): Part[] {
  const before = review.source.instructions, after = review.imported.instructions;
  if (before === after) return [];
  const lines = compareSkillRevision(before, after);
  if (!lines) return [{ kind: "change", index: 0, before: before.split(/\r?\n/), after: after.split(/\r?\n/) }];
  const parts: Part[] = [];
  let index = 0;
  for (const line of lines) {
    const last = parts[parts.length - 1];
    if (line.kind === "same") {
      if (last?.kind === "same") last.lines.push(line.text);
      else parts.push({ kind: "same", lines: [line.text] });
    } else {
      const change = last?.kind === "change" ? last : { kind: "change" as const, index: index++, before: [], after: [] };
      if (change !== last) parts.push(change);
      (line.kind === "removed" ? change.before : change.after).push(line.text);
    }
  }
  return parts;
}

export function suggestSkillRevisionName(source: string, occupied: string[]): string {
  const names = new Set(occupied);
  names.add(source);
  for (let version = 2; version <= 1000; ++version) {
    const suffix = `-v${version}`;
    const name = source.slice(0, 64 - suffix.length).replace(/-+$/, "") + suffix;
    if (!names.has(name)) return name;
  }
  return "";
}

export function selectedSkillRevision(review: ImportedSkillRevision, name: string, occupied: string[],
  useDescription: boolean, changes: number[]): SelectedSkillRevision {
  const parts = skillImportParts(review);
  const available = parts.filter((part) => part.kind === "change").map((part) => part.index);
  if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(name) || name.length > 64 || name === review.source.name || occupied.includes(name)) {
    throw new Error("Choose an unused lowercase skill name of at most 64 characters.");
  }
  if (new Set(changes).size !== changes.length || changes.some((index) => !available.includes(index))) {
    throw new Error("The selected instruction changes are invalid. Review them again.");
  }
  const selected = new Set(changes);
  const instructions = changes.length === 0 ? review.source.instructions : changes.length === available.length
    ? review.imported.instructions : parts.flatMap((part) => part.kind === "same" ? part.lines : selected.has(part.index) ? part.after : part.before).join("\n");
  const description = useDescription ? review.imported.description : review.source.description;
  if (!description.trim() || description.length > 200 || !instructions.trim() || instructions.length > 15000 || instructions.includes("\0")) {
    throw new Error("The selected revision has invalid or oversized fields.");
  }
  if (description === review.source.description && instructions === review.source.instructions) {
    throw new Error("Select at least one change to stage a revision.");
  }
  return { name, description, instructions };
}
