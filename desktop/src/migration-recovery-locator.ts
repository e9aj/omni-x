import type { UnconfirmedMigrationNote } from "./migration-recovery";

const digest = /^[a-f0-9]{64}$/;
export type MigrationLocatedConversation = {
  source_sha256: string; content_sha256: string; status: "matched" | "ambiguous" | "not_found"; conversation_id: string | null;
};

/** Validate the metadata-only response before using a recovered ID for comparison. */
export function parseLocatedConversation(value: unknown, note: UnconfirmedMigrationNote, source: string): MigrationLocatedConversation {
  if (!value || typeof value !== "object" || Array.isArray(value) || !digest.test(source) ||
      source !== note.source_sha256 || !digest.test(note.content_sha256)) throw new Error("Recovery lookup is invalid.");
  const result = value as Record<string, unknown>;
  if (Object.keys(result).sort().join("|") !== "content_sha256|conversation_id|source_sha256|status" ||
      result.source_sha256 !== source || result.content_sha256 !== note.content_sha256 ||
      (result.status !== "matched" && result.status !== "ambiguous" && result.status !== "not_found") ||
      (result.status === "matched" ? typeof result.conversation_id !== "string" || result.conversation_id.length > 220 ||
        /[\u0000-\u001f\u007f]/u.test(result.conversation_id) || !/^.+@(0|[1-9]\d{0,4})$/.test(result.conversation_id)
        : result.conversation_id !== null)) throw new Error("Recovery lookup is invalid.");
  return result as MigrationLocatedConversation;
}
