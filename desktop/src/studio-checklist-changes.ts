import { previewStudioChecklist } from "./studio-checklist";
import { readStudioChecklistImport, reviewedStudioChecklistImport, type ReviewedChecklistImport } from "./studio-checklist-import";
import type { ChecklistControls } from "./studio-checklist-carry";

type Change = { kind: "added" | "removed" | "completed" | "reopened"; text: string; done: boolean };
export type ChecklistChangeReview = {
  source: ReviewedChecklistImport; target: ChecklistControls; changes: Change[]; unchanged: number; report: string;
};

function escapeText(value: string): string {
  return value.trim().replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

/** Compare unique exact labels; a rename appears as one removal and one addition. */
export function reviewChecklistChanges(source: ReviewedChecklistImport, target: ChecklistControls): ChecklistChangeReview {
  const previous = reviewedStudioChecklistImport(source);
  const current = previewStudioChecklist(target.title, target.items);
  const hidden = /[\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u;
  if ([previous.title, current.title, ...previous.items.map(item => item.text), ...target.items.map(item => item.text)]
      .some(text => hidden.test(text))) throw new Error("Hidden formatting characters cannot be compared safely.");
  if (previous.title.trim() !== current.title) throw new Error("The checklist titles must match exactly.");
  const oldLabels = previous.items.map(item => item.text.trim());
  const newLabels = target.items.map(item => item.text.trim());
  if (new Set(oldLabels).size !== oldLabels.length || new Set(newLabels).size !== newLabels.length) {
    throw new Error("Duplicate item labels cannot be compared safely. Use unique labels.");
  }
  const changes: Change[] = [];
  let unchanged = 0;
  target.items.forEach((item, index) => {
    const oldIndex = oldLabels.indexOf(newLabels[index]);
    if (oldIndex < 0) changes.push({ kind: "added", text: item.text, done: item.done });
    else if (previous.items[oldIndex].done !== item.done) {
      changes.push({ kind: item.done ? "completed" : "reopened", text: item.text, done: item.done });
    } else unchanged++;
  });
  previous.items.forEach((item, index) => {
    if (!newLabels.includes(oldLabels[index])) changes.push({ kind: "removed", text: item.text, done: item.done });
  });
  const counts = (kind: Change["kind"]) => changes.filter(change => change.kind === kind).length;
  const lines = [`# Checklist changes — ${escapeText(current.title)}`, "",
    "Local comparison of a selected snapshot and current controls. Exact unique labels are matched. Renames appear as additions and removals.", "",
    `Added: ${counts("added")} · Removed: ${counts("removed")} · Completed: ${counts("completed")} · Reopened: ${counts("reopened")} · Unchanged: ${unchanged}`, ""];
  for (const kind of ["added", "removed", "completed", "reopened"] as const) {
    const group = changes.filter(change => change.kind === kind);
    if (group.length) lines.push(`## ${kind[0].toUpperCase() + kind.slice(1)}`, "",
      ...group.map(change => `- ${escapeText(change.text)} (${change.done ? "complete" : "open"})`), "");
  }
  return { source: { ...source, items: previous.items.map(item => ({ ...item })) },
    target: { title: target.title, items: target.items.map(item => ({ ...item })) }, changes, unchanged, report: lines.join("\n") };
}

/** Re-read the selected file and recheck exact controls before staging. */
export async function reviewedChecklistChanges(
  review: ChecklistChangeReview, file: Pick<File, "name" | "size" | "arrayBuffer">,
  target: () => ChecklistControls, current: () => boolean,
): Promise<string> {
  if (!current()) throw new Error("The comparison is no longer active.");
  const source = await readStudioChecklistImport(file);
  if (!current()) throw new Error("The comparison is no longer active.");
  const checked = reviewChecklistChanges(source, target());
  if (JSON.stringify(checked) !== JSON.stringify(review)) throw new Error("The source or current checklist changed. Compare again.");
  return checked.report;
}
