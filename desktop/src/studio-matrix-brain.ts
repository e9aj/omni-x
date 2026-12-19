import { parseStudioMatrixMarkdown, renderStudioMatrixMarkdown, type StudioMatrix } from "./studio-matrix";

export type StudioMatrixBrainPreview = { path: string; text: string; matrix: StudioMatrix };

function validPath(path: string): boolean {
  return typeof path === "string" && path === path.trim() && path.length > 0 && path.length <= 400 &&
    path.toLowerCase().endsWith(".md") && !/[\\<>:"|?*\u0000-\u001f\u007f]/u.test(path) &&
    !["attachments", ".history"].includes(path.split("/")[0].toLowerCase()) &&
    path.split("/").every((part) => !!part && part !== "." && part !== ".." && !/[. ]$/u.test(part) &&
      !/^(con|prn|aux|nul|conin\$|conout\$|com[1-9¹²³]|lpt[1-9¹²³])$/iu.test(part.split(".")[0]));
}

/** Read an explicitly selected Brain note as a canonical Studio matrix. */
export async function previewStudioMatrixBrain(path: string, read: (path: string) => Promise<unknown>,
  isCurrent: () => boolean = () => true): Promise<StudioMatrixBrainPreview> {
  if (!validPath(path)) throw new Error("Enter a valid relative Brain Markdown path.");
  if (!isCurrent()) throw new Error("The selected path changed. Check it again.");
  const value = await read(path);
  if (!isCurrent()) throw new Error("The selected path changed. Check it again.");
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("The Brain note could not be verified.");
  const note = value as Record<string, unknown>;
  if (note.path !== path || typeof note.content !== "string" || note.content.length > 50_000) {
    throw new Error("The Brain note could not be verified.");
  }
  const matrix = parseStudioMatrixMarkdown(note.content);
  return { path, text: note.content, matrix };
}

/** Re-read the exact source before opening controls. The Brain note is never changed. */
export async function reopenReviewedStudioMatrix(preview: StudioMatrixBrainPreview, path: string,
  read: (path: string) => Promise<unknown>, isCurrent: () => boolean = () => true): Promise<StudioMatrix> {
  if (path !== preview.path || renderStudioMatrixMarkdown(preview.matrix) !== preview.text) {
    throw new Error("The reviewed matrix changed. Check the note again.");
  }
  const fresh = await previewStudioMatrixBrain(path, read, isCurrent);
  if (fresh.text !== preview.text) throw new Error("The Brain note changed. Check it again before reopening.");
  return fresh.matrix;
}
