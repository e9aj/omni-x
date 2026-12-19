import { parseStudioMatrixMarkdown, renderStudioMatrixMarkdown, type StudioMatrix } from "./studio-matrix";
import { readStudioBrainNote } from "./studio-brain-note";

export type StudioMatrixBrainPreview = { path: string; text: string; matrix: StudioMatrix };

/** Read an explicitly selected Brain note as a canonical Studio matrix. */
export async function previewStudioMatrixBrain(path: string, read: (path: string) => Promise<unknown>,
  isCurrent: () => boolean = () => true): Promise<StudioMatrixBrainPreview> {
  const text = await readStudioBrainNote(path, read, 50_000, isCurrent);
  return { path, text, matrix: parseStudioMatrixMarkdown(text) };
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
