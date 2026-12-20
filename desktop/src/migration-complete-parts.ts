export type CompleteMigrationPart = {
  conversation_id: string; source_sha256: string; part: number; total_parts: number;
  title: string; content: string; note_sha256: string; note_bytes: number;
};
const digest = /^[a-f0-9]{64}$/;

/** Validate the exact bounded note returned by the local source reader. */
export async function checkedCompleteMigrationPart(raw: unknown, id: string, source: string, part: number): Promise<CompleteMigrationPart> {
  if (!raw || typeof raw !== "object" || Array.isArray(raw) || !digest.test(source) ||
      !Number.isSafeInteger(part) || part < 0 || part >= 40) throw new Error("Invalid conversation part.");
  const p = raw as CompleteMigrationPart;
  if (p.conversation_id !== id || p.source_sha256 !== source || p.part !== part ||
      !Number.isSafeInteger(p.total_parts) || p.total_parts <= part || p.total_parts > 40 ||
      typeof p.title !== "string" || !/^Conversation [1-9]\d{0,4} - part [1-9]\d? of [1-9]\d?$/.test(p.title) ||
      typeof p.content !== "string" || !p.content.length || p.content.length > 1_000_000 ||
      typeof p.note_sha256 !== "string" || !digest.test(p.note_sha256)) throw new Error("Invalid conversation part.");
  const bytes = new TextEncoder().encode(p.content);
  if (bytes.length !== p.note_bytes) throw new Error("Conversation part size changed.");
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  const actual = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("");
  if (actual !== p.note_sha256) throw new Error("Conversation part fingerprint changed.");
  return p;
}
