import type { UnconfirmedMarkdownNote } from "./markdown-migration-recovery";

const digestPattern = /^[a-f0-9]{64}$/;

async function fingerprint(note: UnconfirmedMarkdownNote, value: unknown) {
  if (!note.path || !digestPattern.test(note.source_sha256) || !digestPattern.test(note.note_sha256) ||
      !Number.isInteger(note.note_bytes) || note.note_bytes < 1 || note.note_bytes > 5_001_000 ||
      !value || typeof value !== "object" || Array.isArray(value) || !globalThis.crypto?.subtle) {
    throw new Error("The exact Brain note could not be verified.");
  }
  const readback = value as Record<string, unknown>;
  if (readback.path !== note.path || typeof readback.content !== "string" || readback.content.length > 5_001_000) {
    throw new Error("The exact Brain note could not be verified.");
  }
  const bytes = new TextEncoder().encode(readback.content);
  if (bytes.length > 5_001_000) throw new Error("The Brain note exceeds the review limit.");
  const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const sha256 = Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
  return { content: readback.content, sha256, matches: sha256 === note.note_sha256 && bytes.length === note.note_bytes };
}

export async function reviewDifferentMarkdownNote(note: UnconfirmedMarkdownNote, value: unknown) {
  const result = await fingerprint(note, value);
  if (result.matches) throw new Error("The note now matches the import. Check the exact note again.");
  return { path: note.path, content: result.content, sha256: result.sha256 };
}

export async function requireCurrentDifferentMarkdownNote(note: UnconfirmedMarkdownNote, reviewedSha256: string, value: unknown) {
  const result = await fingerprint(note, value);
  if (!digestPattern.test(reviewedSha256) || result.matches || result.sha256 !== reviewedSha256) {
    throw new Error("The existing note changed. Review it again before releasing the lock.");
  }
}
