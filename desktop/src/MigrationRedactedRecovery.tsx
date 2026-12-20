import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import MigrationDifferenceReview from "./MigrationDifferenceReview";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";
import { compareRedactedMigrationRecovery, locateRedactedMigrationConversation } from "./migration-redacted-recovery";
import MigrationAlternateRecovery from "./MigrationAlternateRecovery";
import type { RedactedAlternateRecoveryRequest } from "./migration-redacted-alternate-recovery";

export default function MigrationRedactedRecovery({ note, existingSha256, sourcePath, sourceSha256, conversationId, disabled, onRecover }: {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string; conversationId: string; disabled: boolean;
  onRecover: (request: RedactedAlternateRecoveryRequest) => Promise<boolean>;
}) {
  const [phrases, setPhrases] = useState("");
  const [createPhrases, setCreatePhrases] = useState("");
  const [result, setResult] = useState<MigrationRecoveryComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [locatedId, setLocatedId] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    generation.current++; setPhrases(""); setCreatePhrases(""); setResult(undefined); setBusy(false); setNotice(""); setLocatedId("");
    return () => { generation.current++; };
  }, [note.path, note.source_sha256, note.content_sha256, note.redacted_position, existingSha256, sourcePath, sourceSha256, conversationId]);
  const sourceAvailable = !!sourcePath.trim() && sourceSha256 === note.source_sha256;
  const selectedId = locatedId || conversationId;
  const available = sourceAvailable && !!selectedId && (note.redacted_position === undefined || Number(selectedId.split("@").at(-1)) === note.redacted_position);

  async function locate() {
    if (disabled || busy || !sourceAvailable) return;
    const ticket = ++generation.current;
    setBusy(true); setLocatedId(""); setCreatePhrases(""); setResult(undefined); setNotice("Locating the saved position in the exact local export…");
    try {
      const id = await locateRedactedMigrationConversation(note, sourcePath, sourceSha256,
        (path, offset) => invoke("backend_brain_import_conversations", { path, offset }), () => generation.current === ticket);
      if (generation.current !== ticket) return;
      setLocatedId(id); setNotice(`Located export position ${Number(id.split("@").at(-1)) + 1}. Re-enter the original phrases to verify the exact reviewed note.`);
    } catch (error) {
      if (generation.current === ticket) setNotice(error instanceof Error ? error.message : "The original position could not be located.");
    } finally { if (generation.current === ticket) setBusy(false); }
  }

  async function compare() {
    if (disabled || busy || !available || !phrases.trim()) return;
    const ticket = ++generation.current;
    setBusy(true); setResult(undefined); setNotice("Verifying the original export and existing Brain note locally…");
    try {
      const comparison = await compareRedactedMigrationRecovery(note, existingSha256, sourcePath, sourceSha256, selectedId,
        phrases.split(/\r?\n/).map((line) => line.trim()).filter(Boolean),
        (path, id, sha256) => invoke("backend_brain_inspect_conversation", { path, conversationId: id, sourceSha256: sha256 }),
        (path) => invoke("backend_brain_note", { path }), () => generation.current === ticket);
      if (generation.current !== ticket) return;
      setResult(comparison); setPhrases("");
      setNotice("Both versions were verified. The phrases were cleared from this view. No note or recovery lock changed.");
    } catch (error) {
      if (generation.current === ticket) setNotice(error instanceof Error ? error.message : "The comparison could not be verified.");
    } finally { if (generation.current === ticket) setBusy(false); }
  }

  return <section className="candidate" aria-label="Reconstruct redacted import">
    <h5>Compare redacted import</h5>
    <p>Inspect the exact original export and locate its saved position or select the original conversation. Re-enter the original redaction phrases to reconstruct the reviewed note. Phrases stay in this view and are never saved to the recovery journal.</p>
    {note.redacted_position !== undefined && <button type="button" disabled={disabled || busy || !sourceAvailable} onClick={() => void locate()}>Locate saved conversation position</button>}
    <label>Original exact phrases, one per line<textarea className="document-preview" rows={4} maxLength={20_000}
      autoComplete="off" spellCheck={false} value={phrases} disabled={disabled || busy}
      onChange={(event) => { setPhrases(event.target.value); setCreatePhrases(""); setResult(undefined); setNotice(""); }} /></label>
    <button type="button" disabled={disabled || busy || !available || !phrases.trim()} onClick={() => void compare()}>Verify and compare redacted note</button>
    <button type="button" disabled={busy} onClick={() => { setPhrases(""); setCreatePhrases(""); setResult(undefined); setNotice("Redaction review cleared."); }}>Clear redaction review</button>
    {result && <>
      <MigrationDifferenceReview key={result.existingSha256} original={result.expected} existing={result.existing} />
      <label>Reconstructed reviewed note<textarea className="document-preview" readOnly value={result.expected} /></label>
      <label>Existing Brain note<textarea className="document-preview" readOnly value={result.existing} /></label>
      <label>Re-enter original redaction phrases to create at a new path<textarea className="document-preview" rows={4} maxLength={20_000}
        autoComplete="off" spellCheck={false} value={createPhrases} disabled={disabled || busy}
        onChange={(event) => setCreatePhrases(event.target.value)} /></label>
      {!!createPhrases.trim() && <MigrationAlternateRecovery key={`${note.path}:${existingSha256}:${sourceSha256}:${selectedId}`}
        selectionLabel="redacted conversation"
        context={{ note, existingSha256, sourcePath, sourceSha256, conversationId: selectedId,
          phrases: createPhrases.split(/\r?\n/).map((line) => line.trim()).filter(Boolean) }}
        disabled={disabled || busy} onRecover={async (request) => {
          try { return await onRecover(request); } finally { setCreatePhrases(""); }
        }} />}
      <p className="muted">Phrases are used only for this local check and cleared after the attempt. The recovery journal stores no phrases.</p>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
