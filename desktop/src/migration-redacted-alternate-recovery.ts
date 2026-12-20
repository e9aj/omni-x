import { compareRedactedMigrationRecovery } from "./migration-redacted-recovery";
import { requireMissingMigrationDestinations } from "./migration-destination-preflight";
import { verifyUnconfirmedMigrationNote, type UnconfirmedMigrationNote } from "./migration-recovery";

export type RedactedAlternateRecoveryRequest = {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string;
  conversationId: string; phrases: string[]; destination: string;
};

/** Reconstruct with transient phrases and create only the exact reviewed redacted note. */
export async function recoverRedactedMigrationToNewDestination(options: RedactedAlternateRecoveryRequest & {
  inspect: (path: string, id: string, sha: string) => Promise<unknown>;
  read: (path: string) => Promise<unknown>;
  journal: (note: UnconfirmedMigrationNote) => void;
  create: (path: string, content: string) => Promise<unknown>;
  settle: (note: UnconfirmedMigrationNote) => void;
  isCurrent: () => boolean;
}): Promise<number> {
  const { note, existingSha256, sourcePath, sourceSha256, conversationId, phrases, destination, inspect, read } = options;
  const current = () => { if (!options.isCurrent()) throw new Error("The recovery review changed. Start again."); };
  if (!note.redacted || note.excerpt || destination.normalize("NFC").toLocaleLowerCase("en-US") === note.path.normalize("NFC").toLocaleLowerCase("en-US")) {
    throw new Error("Choose a new destination for the redacted note.");
  }
  current();
  const comparison = await compareRedactedMigrationRecovery(note, existingSha256, sourcePath, sourceSha256, conversationId, phrases, inspect, read, options.isCurrent);
  current();
  await requireMissingMigrationDestinations([destination], read);
  current();
  const pending: UnconfirmedMigrationNote = { path: destination, conversation_id: conversationId,
    source_sha256: sourceSha256, content_sha256: note.content_sha256, redacted: true,
    redacted_position: Number(conversationId.split("@").at(-1)) };
  // The journal contains only digests and the numeric position, never phrases or text.
  options.journal(pending);
  current();
  const receipt = await options.create(destination, comparison.expected);
  current();
  if (!receipt || typeof receipt !== "object" || Array.isArray(receipt) || (receipt as { path?: unknown }).path !== destination) {
    throw new Error("The create outcome could not be confirmed.");
  }
  const readback = await read(destination);
  current();
  const size = await verifyUnconfirmedMigrationNote(pending, readback);
  current();
  options.settle(pending);
  return size;
}
