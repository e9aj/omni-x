import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import MigrationDifferenceReview from "./MigrationDifferenceReview";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";
import { compareRedactedMigrationRecovery } from "./migration-redacted-recovery";

export default function MigrationRedactedRecovery({ note, existingSha256, sourcePath, sourceSha256, conversationId, disabled }: {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string; conversationId: string; disabled: boolean;
}) {
  const [phrases, setPhrases] = useState("");
  const [result, setResult] = useState<MigrationRecoveryComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    generation.current++; setPhrases(""); setResult(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [note.path, note.source_sha256, note.content_sha256, existingSha256, sourcePath, sourceSha256, conversationId]);
  const available = !!sourcePath.trim() && sourceSha256 === note.source_sha256 && !!conversationId;

  async function compare() {
    if (disabled || busy || !available || !phrases.trim()) return;
    const ticket = ++generation.current;
    setBusy(true); setResult(undefined); setNotice("Verifying the original export and existing Brain note locally…");
    try {
      const comparison = await compareRedactedMigrationRecovery(note, existingSha256, sourcePath, sourceSha256, conversationId,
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
    <p>Inspect the exact original export and select its original conversation. Re-enter the original redaction phrases to reconstruct the reviewed note. Phrases stay in this view and are never saved to the recovery journal.</p>
    <label>Original exact phrases, one per line<textarea className="document-preview" rows={4} maxLength={20_000}
      autoComplete="off" spellCheck={false} value={phrases} disabled={disabled || busy}
      onChange={(event) => { setPhrases(event.target.value); setResult(undefined); setNotice(""); }} /></label>
    <button type="button" disabled={disabled || busy || !available || !phrases.trim()} onClick={() => void compare()}>Verify and compare redacted note</button>
    <button type="button" disabled={busy} onClick={() => { setPhrases(""); setResult(undefined); setNotice("Redaction review cleared."); }}>Clear redaction review</button>
    {result && <>
      <MigrationDifferenceReview key={result.existingSha256} original={result.expected} existing={result.existing} />
      <label>Reconstructed reviewed note<textarea className="document-preview" readOnly value={result.expected} /></label>
      <label>Existing Brain note<textarea className="document-preview" readOnly value={result.existing} /></label>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
