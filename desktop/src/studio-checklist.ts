export type ChecklistItem = { text: string; done: boolean };

function validLine(value: unknown, max: number): value is string {
  return typeof value === "string" && !!value.trim() && value.length <= max && !/[\u0000-\u001f\u007f]/u.test(value);
}
function escapeText(value: string): string {
  return value.trim().replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

export function previewStudioChecklist(title: string, items: ChecklistItem[]) {
  if (!validLine(title, 100) || !Array.isArray(items) || !items.length || items.length > 30 ||
      items.some((item) => !item || !validLine(item.text, 300) || typeof item.done !== "boolean")) {
    throw new Error("Enter a title and one to thirty complete checklist items.");
  }
  const completed = items.filter((item) => item.done).length;
  const text = [`# ${escapeText(title)}`, "", `Checklist progress: ${completed} of ${items.length} items marked complete by the user.`, "",
    ...items.map((item) => `- [${item.done ? "x" : " "}] ${escapeText(item.text)}`), ""].join("\n");
  return { source: JSON.stringify({ title, items }), title: title.trim(), text, completed, total: items.length };
}

export type ChecklistPreview = ReturnType<typeof previewStudioChecklist>;
export function reviewedStudioChecklist(preview: ChecklistPreview, title: string, items: ChecklistItem[]) {
  const checked = previewStudioChecklist(title, items);
  if (JSON.stringify(preview) !== JSON.stringify(checked)) throw new Error("The checklist changed. Preview it again.");
  return checked;
}
