import { useState } from "react";
import { validateMigrationDestinations } from "./migration-destination-preflight";
import type { UnconfirmedMigrationNote } from "./migration-recovery";

export type MigrationAlternateRecoveryRequest = {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string;
  conversationId: string; destination: string;
};

export default function MigrationAlternateRecovery<T extends { note: UnconfirmedMigrationNote }>({ context, disabled, onRecover, selectionLabel = "full conversation" }: {
  context: T; disabled: boolean; selectionLabel?: string;
  onRecover: (request: T & { destination: string }) => Promise<boolean>;
}) {
  const [path, setPath] = useState("");
  const [reviewed, setReviewed] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  function review() {
    try {
      const destination = path.trim();
      validateMigrationDestinations([destination]);
      if (destination.normalize("NFC").toLocaleLowerCase("en-US") === context.note.path.normalize("NFC").toLocaleLowerCase("en-US")) throw new Error("Choose a different destination.");
      setReviewed(destination); setNotice("Review the destination and original text above before confirming.");
    } catch (error) { setNotice(error instanceof Error ? error.message : "Choose a valid new destination."); }
  }
  return <section className="candidate" aria-label={`Recover ${selectionLabel} to a new note`}>
    <h5>Recover to a new Brain note</h5>
    <p>The existing note and its recovery lock remain unchanged. The exact original reviewed {selectionLabel} above can be created at a different, unused path.</p>
    <label>New Brain note path<input value={path} maxLength={400} disabled={disabled || busy} placeholder="imports/recovered.md"
      onChange={(event) => { setPath(event.target.value); setReviewed(""); setNotice(""); }} /></label>
    {!reviewed ? <button type="button" disabled={disabled || busy || !path.trim()} onClick={review}>Review new destination</button> : <>
      <p role="status">Create the reviewed {selectionLabel} at {reviewed}. No existing note will be overwritten.</p>
      <button type="button" disabled={disabled || busy} onClick={() => {
        if (disabled || busy || reviewed !== path.trim()) return;
        setBusy(true);
        void onRecover({ ...context, destination: reviewed }).then((ok) => {
          if (ok) { setPath(""); setReviewed(""); setNotice("The new note was created and verified."); }
          else { setReviewed(""); setNotice("Recovery was not confirmed. Check the recovery list before trying again."); }
        }).catch(() => { setReviewed(""); setNotice("Recovery was not confirmed. Check the recovery list before trying again."); })
          .finally(() => setBusy(false));
      }}>Confirm create at new destination</button>
      <button type="button" disabled={busy} onClick={() => { setReviewed(""); setNotice("Destination review cancelled."); }}>Cancel destination review</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
