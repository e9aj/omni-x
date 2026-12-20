import { readStudioChecklistImport, reviewedStudioChecklistImport, type ReviewedChecklistImport } from "./studio-checklist-import";
import { previewStudioChecklist, type ChecklistItem } from "./studio-checklist";

export type ChecklistControls = { title: string; items: ChecklistItem[] };
export type ChecklistCarryReview = {
  source: ReviewedChecklistImport;
  target: ChecklistControls;
  matches: { targetIndex: number; sourceIndex: number; text: string }[];
};

function copyControls(value: ChecklistControls): ChecklistControls {
  return { title: value.title, items: value.items.map((item) => ({ ...item })) };
}

/** Match only exact, unique item labels in the same named checklist. */
export function reviewChecklistCarry(source: ReviewedChecklistImport, target: ChecklistControls): ChecklistCarryReview {
  const checked = reviewedStudioChecklistImport(source);
  previewStudioChecklist(target.title, target.items);
  if (checked.title.trim() !== target.title.trim()) throw new Error("The source and current checklist titles must match exactly.");
  const sourceLabels = checked.items.map((item) => item.text.trim());
  const targetLabels = target.items.map((item) => item.text.trim());
  const matches: ChecklistCarryReview["matches"] = [];
  target.items.forEach((item, targetIndex) => {
    const label = targetLabels[targetIndex];
    if (item.done || targetLabels.indexOf(label) !== targetLabels.lastIndexOf(label) ||
        sourceLabels.indexOf(label) < 0 || sourceLabels.indexOf(label) !== sourceLabels.lastIndexOf(label)) return;
    const sourceIndex = sourceLabels.indexOf(label);
    if (checked.items[sourceIndex].done) matches.push({ targetIndex, sourceIndex, text: item.text });
  });
  return { source: { ...source, items: checked.items.map((item) => ({ ...item })) }, target: copyControls(target), matches };
}

export async function applyReviewedChecklistCarry(
  review: ChecklistCarryReview, selected: number[], file: Pick<File, "name" | "size" | "arrayBuffer">,
  current: () => ChecklistControls, isCurrent: () => boolean,
): Promise<ChecklistControls> {
  if (!isCurrent()) throw new Error("The review is no longer active.");
  const fresh = await readStudioChecklistImport(file);
  if (!isCurrent()) throw new Error("The review is no longer active.");
  const checked = reviewChecklistCarry(fresh, current());
  if (JSON.stringify(checked) !== JSON.stringify(review)) throw new Error("The source or current checklist changed. Review again.");
  if (!selected.length || new Set(selected).size !== selected.length ||
      selected.some((index) => !Number.isInteger(index) || !checked.matches.some((match) => match.targetIndex === index))) {
    throw new Error("Select only reviewed matching items.");
  }
  const indices = new Set(selected);
  return { title: checked.target.title, items: checked.target.items.map((item, index) => indices.has(index) ? { ...item, done: true } : { ...item }) };
}
