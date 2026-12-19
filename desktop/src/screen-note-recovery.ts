export type UnconfirmedScreenNote = { path: string; content: string };

export function exactScreenNoteReadback(note: UnconfirmedScreenNote, value: unknown): boolean {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const result = value as Record<string, unknown>;
  return result.path === note.path && result.content === note.content;
}

export function isExplicitMissingScreenNote(error: unknown): boolean {
  return error === "Brain note not found" || (error instanceof Error && error.message === "Brain note not found");
}
