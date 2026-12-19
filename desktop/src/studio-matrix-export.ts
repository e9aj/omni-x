import { renderStudioMatrixMarkdown, type StudioMatrix } from "./studio-matrix";

/** Only export the exact, still-current snapshot that was shown for review. */
export function reviewedStudioMatrixExport(preview: string, current: StudioMatrix): string {
  const text = renderStudioMatrixMarkdown(current);
  if (!preview || preview !== text) throw new Error("The matrix changed. Prepare and review a new snapshot.");
  return text;
}
