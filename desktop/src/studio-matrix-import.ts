import { parseStudioMatrixMarkdown, renderStudioMatrixMarkdown, type StudioMatrix } from "./studio-matrix";

export type ReviewedMatrixImport = { filename: string; text: string; matrix: StudioMatrix };

/** Read only a bounded, exact Studio snapshot selected by the owner. */
export async function readStudioMatrixImport(file: Pick<File, "name" | "size" | "arrayBuffer">): Promise<ReviewedMatrixImport> {
  if (!/\.md$/i.test(file.name) || file.size < 1 || file.size > 200_000) {
    throw new Error("Choose a Studio matrix Markdown file of at most 200 KB.");
  }
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size || bytes.byteLength > 200_000) throw new Error("The selected file size changed.");
  const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  const matrix = parseStudioMatrixMarkdown(text);
  return { filename: file.name, text, matrix };
}

export function reviewedStudioMatrixImport(preview: ReviewedMatrixImport): StudioMatrix {
  if (renderStudioMatrixMarkdown(preview.matrix) !== preview.text) throw new Error("The reviewed matrix changed. Select the file again.");
  return parseStudioMatrixMarkdown(preview.text);
}
