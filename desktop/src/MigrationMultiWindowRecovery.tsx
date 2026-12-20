import { useEffect, useRef, useState, type ReactNode } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";
import { compareMultiWindowRecovery, discardUnreadableMultiWindowRecovery, findMultiWindowRecovery } from "./migration-multi-window-recovery";
import MigrationDifferenceReview from "./MigrationDifferenceReview";

export default function MigrationMultiWindowRecovery({ note, existingSha256, sourcePath, sourceSha256, disabled, children }: {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string;
  disabled: boolean; children: ReactNode;
}) {
  const [result, setResult] = useState<MigrationRecoveryComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [reset, setReset] = useState(0);
  const generation = useRef(0);
  const live = useRef({ sourcePath, sourceSha256, disabled, note, existingSha256 });
  live.current = { sourcePath, sourceSha256, disabled, note, existingSha256 };
  useEffect(() => {
    generation.current++; setResult(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [note.path, note.source_sha256, note.content_sha256, existingSha256, sourcePath, sourceSha256]);
  let record: ReturnType<typeof findMultiWindowRecovery>;
  let invalid = false;
  try { record = findMultiWindowRecovery(localStorage, note); } catch { invalid = true; }
  async function compare() {
    if (!record || disabled || busy) return;
    const ticket = ++generation.current;
    const binding = JSON.stringify([record, sourcePath, sourceSha256, existingSha256]);
    const current = () => {
      const state = live.current;
      if (generation.current !== ticket || state.disabled || state.sourcePath !== sourcePath ||
          state.sourceSha256 !== sourceSha256 || state.existingSha256 !== existingSha256) return false;
      try {
        return JSON.stringify([findMultiWindowRecovery(localStorage, state.note), state.sourcePath, state.sourceSha256, state.existingSha256]) === binding;
      } catch { return false; }
    };
    setBusy(true); setResult(undefined); setNotice("Verifying the exact export and current Brain note…");
    try {
      const comparison = await compareMultiWindowRecovery(record, existingSha256, sourcePath, sourceSha256,
        (path, offset) => invoke("backend_brain_import_conversations", { path, offset }),
        (path, conversationId, sourceSha256, offset) => invoke("backend_brain_inspect_message_window", { path, conversationId, sourceSha256, offset }),
        (path) => invoke("backend_brain_note", { path }), current);
      if (current()) { setResult(comparison); setNotice("Both versions were verified. No note or recovery lock changed."); }
    } catch { if (generation.current === ticket) setNotice("The original selection or current note could not be verified. Refresh and review again."); }
    finally { if (generation.current === ticket) setBusy(false); }
  }
  if (invalid) return <section className="candidate" aria-label="Combined recovery metadata unavailable">
    <p role="alert">Combined comparison metadata is unreadable. The ordinary recovery lock remains in place.</p>
    <button type="button" disabled={disabled} onClick={() => {
      if (!window.confirm("Discard only the unreadable combined comparison metadata? Brain notes and recovery locks remain unchanged.")) return;
      try { discardUnreadableMultiWindowRecovery(localStorage); setReset(reset + 1); }
      catch { setNotice("Comparison metadata could not be removed."); }
    }}>Discard unreadable comparison metadata</button>
    {notice && <p role="status">{notice}</p>}
  </section>;
  if (!record) return <>{children}</>;
  return <section className="candidate" aria-label="Compare original combined messages">
    <h5>Compare original combined passages</h5>
    <p className="muted">Inspect the exact original export first. Numeric page selections reconstruct the reviewed draft without storing conversation text. Comparison leaves the note and recovery lock unchanged.</p>
    <button type="button" disabled={disabled || busy || !sourcePath || sourceSha256 !== note.source_sha256} onClick={() => void compare()}>
      {busy ? "Verifying locally…" : "Compare original combined passages"}
    </button>
    {result && <><MigrationDifferenceReview key={result.existingSha256} original={result.expected} existing={result.existing} />
      <label>Original reviewed import<textarea className="document-preview" readOnly value={result.expected} /></label>
      <label>Existing Brain note<textarea className="document-preview" readOnly value={result.existing} /></label>
      <button type="button" onClick={() => { setResult(undefined); setNotice("Comparison cleared."); }}>Clear comparison</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
