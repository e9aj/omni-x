import { useEffect, useRef, useState, type ReactNode } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";
import { compareFragmentRecovery, discardUnreadableFragmentRecovery, findFragmentRecovery } from "./migration-fragment-recovery";
import MigrationDifferenceReview from "./MigrationDifferenceReview";
import MigrationAlternateRecovery from "./MigrationAlternateRecovery";
import type { MigrationSelectionAlternateRequest } from "./migration-selection-alternate-recovery";

export default function MigrationFragmentRecovery({ note, existingSha256, sourcePath, sourceSha256, disabled, children, onRecover }: {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string;
  disabled: boolean; children: ReactNode;
  onRecover: (request: MigrationSelectionAlternateRequest) => Promise<boolean>;
}) {
  const [result, setResult] = useState<MigrationRecoveryComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [, reset] = useState(0);
  const generation = useRef(0);
  const live = useRef({ note, existingSha256, sourcePath, sourceSha256, disabled });
  live.current = { note, existingSha256, sourcePath, sourceSha256, disabled };
  useEffect(() => {
    generation.current++; setResult(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [note.path, note.source_sha256, note.content_sha256, existingSha256, sourcePath, sourceSha256]);
  let record: ReturnType<typeof findFragmentRecovery>;
  let invalid = false;
  try { record = findFragmentRecovery(localStorage, note); } catch { invalid = true; }
  async function compare() {
    if (!record || disabled || busy) return;
    const ticket = ++generation.current;
    const binding = JSON.stringify([record, existingSha256, sourcePath, sourceSha256]);
    const current = () => {
      const s = live.current;
      if (ticket !== generation.current || s.disabled) return false;
      try { return JSON.stringify([findFragmentRecovery(localStorage, s.note), s.existingSha256, s.sourcePath, s.sourceSha256]) === binding; }
      catch { return false; }
    };
    setBusy(true); setResult(undefined); setNotice("Verifying the original passage and current Brain note…");
    try {
      const comparison = await compareFragmentRecovery(record, existingSha256, sourcePath, sourceSha256,
        (path, offset) => invoke("backend_brain_import_conversations", { path, offset }),
        (path, conversationId, sourceSha256, index, offset) => invoke("backend_brain_inspect_message_fragment", { path, conversationId, sourceSha256, index, offset }),
        (path) => invoke("backend_brain_note", { path }), current);
      if (current()) { setResult(comparison); setNotice("Both versions were verified. No note or recovery lock changed."); }
    } catch { if (ticket === generation.current) setNotice("The original passage or current note could not be verified. Inspect the exact export again."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  if (invalid) return <section className="candidate"><p role="alert">Long-message comparison metadata is unreadable. The ordinary recovery lock remains in place.</p>
    <button type="button" disabled={disabled} onClick={() => {
      if (!window.confirm("Discard only unreadable passage metadata? Brain notes and recovery locks remain unchanged.")) return;
      try { discardUnreadableFragmentRecovery(localStorage); reset(n => n + 1); }
      catch { setNotice("Comparison metadata could not be removed."); }
    }}>Discard unreadable passage metadata</button>{notice && <p role="status">{notice}</p>}</section>;
  if (!record) return <>{children}</>;
  return <section className="candidate" aria-label="Compare original long-message passage">
    <h5>Compare original selected passage</h5>
    <p className="muted">Numeric selection metadata reconstructs the passage from the exact local export. This check leaves both notes and the recovery lock unchanged.</p>
    <button type="button" disabled={disabled || busy || !sourcePath || sourceSha256 !== note.source_sha256} onClick={() => void compare()}>
      {busy ? "Verifying locally…" : "Compare original passage"}</button>
    {result && <><MigrationDifferenceReview key={result.existingSha256} original={result.expected} existing={result.existing} />
      <label>Original reviewed passage<textarea className="document-preview" readOnly value={result.expected} /></label>
      <label>Existing Brain note<textarea className="document-preview" readOnly value={result.existing} /></label>
      <MigrationAlternateRecovery key={`${note.path}:${existingSha256}:${sourceSha256}`} selectionLabel="selected passage"
        context={{ kind: "fragment" as const, note, existingSha256, sourcePath, sourceSha256 }} disabled={disabled || busy} onRecover={onRecover} />
      <button type="button" onClick={() => { setResult(undefined); setNotice("Comparison cleared."); }}>Clear comparison</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
