import { compareMigrationRecovery } from "./migration-recovery-comparison";
import { requireMissingMigrationDestinations } from "./migration-destination-preflight";
import { verifyUnconfirmedMigrationNote, type UnconfirmedMigrationNote } from "./migration-recovery";

/** Recover a reviewed full conversation to a new path. The original lock is untouched. */
export async function recoverMigrationToNewDestination(options: {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string;
  conversationId: string; destination: string;
  inspect: (path: string, id: string, sha256: string) => Promise<unknown>;
  read: (path: string) => Promise<unknown>;
  journal: (note: UnconfirmedMigrationNote) => void;
  create: (path: string, id: string, source: string, destination: string, digest: string) => Promise<unknown>;
  settle: (note: UnconfirmedMigrationNote) => void;
  isCurrent?: () => boolean;
}): Promise<number> {
  const { note, existingSha256, sourcePath, sourceSha256, conversationId, destination, inspect, read, journal, create, settle } = options;
  const current = () => { if (options.isCurrent && !options.isCurrent()) throw new Error("The recovery review changed. Start again."); };
  if (note.excerpt || note.redacted || destination.normalize("NFC").toLocaleLowerCase("en-US") === note.path.normalize("NFC").toLocaleLowerCase("en-US")) {
    throw new Error("Choose a new destination for a full conversation recovery.");
  }
  current();
  await compareMigrationRecovery(note, existingSha256, sourcePath, sourceSha256, conversationId, inspect, read, () => !options.isCurrent || options.isCurrent());
  current();
  await requireMissingMigrationDestinations([destination], read);
  current();
  const pending: UnconfirmedMigrationNote = { path: destination, conversation_id: conversationId,
    source_sha256: sourceSha256, content_sha256: note.content_sha256 };
  // Persist before the create. Any uncertain outcome leaves the new lock in place.
  journal(pending);
  current();
  const result = await create(sourcePath, conversationId, sourceSha256, destination, note.content_sha256);
  current();
  if (!result || typeof result !== "object" || Array.isArray(result)) throw new Error("The create outcome could not be confirmed. Check the new recovery lock.");
  const receipt = result as Record<string, unknown>;
  if (receipt.path !== destination || receipt.source_sha256 !== sourceSha256 ||
      !Number.isInteger(receipt.size) || (receipt.size as number) < 1 || (receipt.size as number) > 5_000_000) {
    throw new Error("The create outcome could not be confirmed. Check the new recovery lock.");
  }
  const readback = await read(destination);
  current();
  const size = await verifyUnconfirmedMigrationNote(pending, readback);
  current();
  settle(pending);
  return size;
}
