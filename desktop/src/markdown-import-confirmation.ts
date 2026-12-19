export type MarkdownImportConfirmation = {
  sourcePath: string;
  destination: string;
  sourceSha256: string;
  noteSha256: string;
  noteBytes: number;
  characters: number;
};

type InspectedMarkdown = Pick<MarkdownImportConfirmation, "characters"> & {
  source_sha256: string;
  note_sha256: string;
  note_bytes: number;
};

export function markdownImportConfirmation(sourcePath: string, destination: string, inspected: InspectedMarkdown): MarkdownImportConfirmation {
  return {
    sourcePath: sourcePath.trim(), destination: destination.trim(),
    sourceSha256: inspected.source_sha256, noteSha256: inspected.note_sha256,
    noteBytes: inspected.note_bytes, characters: inspected.characters,
  };
}

export function matchesMarkdownImportConfirmation(
  confirmed: MarkdownImportConfirmation | undefined,
  sourcePath: string,
  destination: string,
  inspected: InspectedMarkdown | undefined,
): boolean {
  if (!confirmed || !inspected) return false;
  const current = markdownImportConfirmation(sourcePath, destination, inspected);
  return Object.keys(current).every((key) => current[key as keyof MarkdownImportConfirmation] === confirmed[key as keyof MarkdownImportConfirmation]);
}
