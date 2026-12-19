export type UnconfirmedStudioNote = { path: string; content_sha256: string };

export async function studioNoteDigest(content: string): Promise<string> {
  if (!globalThis.crypto?.subtle || typeof content !== "string" || !content || content.length > 100_000) {
    throw new Error("Local Studio note hashing is unavailable.");
  }
  const bytes = new TextEncoder().encode(content);
  if (bytes.length > 500_000) throw new Error("Studio note exceeds its review limit.");
  const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash), (value) => value.toString(16).padStart(2, "0")).join("");
}

export function studioDestinationAvailable(path: string, uncertain: UnconfirmedStudioNote[]): boolean {
  return Boolean(path.trim()) && uncertain.length < 5 && !uncertain.some((note) => note.path === path.trim());
}

export async function exactStudioNoteReadback(note: UnconfirmedStudioNote, value: unknown): Promise<boolean> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const result = value as Record<string, unknown>;
  return result.path === note.path && typeof result.content === "string" &&
    /^[a-f0-9]{64}$/.test(note.content_sha256) &&
    await studioNoteDigest(result.content) === note.content_sha256;
}
