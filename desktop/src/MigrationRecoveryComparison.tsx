import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { compareMigrationRecovery, type MigrationRecoveryComparison as Comparison } from "./migration-recovery-comparison";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import MigrationDifferenceReview from "./MigrationDifferenceReview";

export default function MigrationRecoveryComparison({ note, existingSha256, sourcePath, sourceSha256, conversationId, disabled }: {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string; conversationId: string; disabled: boolean;
}) {
  const [result, setResult] = useState<Comparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    generation.current++; setResult(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [note.path, note.source_sha256, note.content_sha256, existingSha256, sourcePath, sourceSha256, conversationId]);
  const available = !!conversationId && !!sourcePath.trim() && sourceSha256 === note.source_sha256;
  async function compare() {
    if (disabled || busy || !available) return;
    const ticket = ++generation.current;
    setBusy(true); setResult(undefined); setNotice("Verifying the original import and current Brain note…");
    try {
      const comparison = await compareMigrationRecovery(note, existingSha256, sourcePath, sourceSha256, conversationId,
        (path, id, sha256) => invoke("backend_brain_inspect_conversation", { path, conversationId: id, sourceSha256: sha256 }),
        (path) => invoke("backend_brain_note", { path }), () => generation.current === ticket);
      if (generation.current === ticket) {
        setResult(comparison); setNotice("Both versions were verified for this comparison. No note or recovery lock changed.");
      }
    } catch (error) {
      if (generation.current === ticket) setNotice(error instanceof Error ? error.message : "Comparison could not be verified.");
    } finally { if (generation.current === ticket) setBusy(false); }
  }
  return <section className="candidate" aria-label="Compare original import with existing note">
    <h5>Compare original import</h5>
    <p className="muted">Inspect the original export above and select the conversation used for this import. The exact reviewed content and the existing note must both match their recorded fingerprints. This comparison does not release the lock or change either note.</p>
    <button type="button" disabled={disabled || busy || !available} onClick={() => void compare()}>{busy ? "Verifying locally…" : "Compare selected original conversation"}</button>
    {result && <>
      <MigrationDifferenceReview key={result.existingSha256} original={result.expected} existing={result.existing} />
      <label>Original reviewed import<textarea className="document-preview" readOnly value={result.expected} /></label>
      <label>Existing Brain note<textarea className="document-preview" readOnly value={result.existing} /></label>
      <button type="button" onClick={() => { setResult(undefined); setNotice("Comparison cleared from this view."); }}>Clear comparison</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
