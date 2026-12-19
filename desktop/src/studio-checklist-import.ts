import { parseStudioChecklistMarkdown, previewStudioChecklist, type ChecklistItem } from "./studio-checklist";

export type ReviewedChecklistImport = { filename: string; text: string; title: string; items: ChecklistItem[] };

export async function readStudioChecklistImport(file: Pick<File, "name" | "size" | "arrayBuffer">): Promise<ReviewedChecklistImport> {
  if (!/\.md$/i.test(file.name) || file.size < 1 || file.size > 100_000) {
    throw new Error("Choose a Studio checklist Markdown file of at most 100 KB.");
  }
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size || bytes.byteLength > 100_000) throw new Error("The selected file size changed.");
  const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
  return { filename: file.name, text, ...parseStudioChecklistMarkdown(text) };
}

export function reviewedStudioChecklistImport(preview: ReviewedChecklistImport): { title: string; items: ChecklistItem[] } {
  if (previewStudioChecklist(preview.title, preview.items).text !== preview.text) {
    throw new Error("The reviewed checklist changed. Select the file again.");
  }
  return parseStudioChecklistMarkdown(preview.text);
}
