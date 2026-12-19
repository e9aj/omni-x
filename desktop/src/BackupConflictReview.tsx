import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { compareBackupNoteConflict, type BackupNoteConflict } from "./backup-note-conflict";
import type { BackupNote } from "./backup-note-preview";

export function BackupConflictReview({ archive, note, destination, connected }: {
  archive: string; note: BackupNote; destination: string; connected: boolean;
}) {
  const password = useRef<HTMLInputElement>(null);
  const [result, setResult] = useState<BackupNoteConflict>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function compare() {
    const field = password.current;
    if (!field || !field.reportValidity() || busy || !connected) return;
    const passphrase = field.value;
    field.value = "";
    setBusy(true); setResult(undefined); setNotice("");
    try {
      const comparison = await compareBackupNoteConflict(note, destination,
        selected => invoke<unknown>("backend_backup_notes", { action: "inspect", archive, passphrase,
          notePath: selected.path, noteSha256: selected.sha256 }),
        path => invoke<unknown>("backend_brain_note", { path }));
      setResult(comparison);
      setNotice(comparison.identical ? "The exact contents match at the time of this read."
        : "The exact contents differ. Choose a new destination to recover the archived note.");
    } catch {
      setNotice("The archived or current note could not be verified. No files were changed.");
    } finally { setBusy(false); }
  }
  return <details className="candidate">
    <summary>Compare archive with existing Brain note</summary>
    <p>Read the exact archived and current content locally. This comparison cannot overwrite either note and reflects the time of the reads.</p>
    <p>Archive note: {note.path} · Brain destination: {destination}</p>
    <label>Archive passphrase<input ref={password} type="password" autoComplete="off" minLength={12} maxLength={1024} required disabled={busy} /></label>
    <button type="button" disabled={!connected || busy} onClick={() => void compare()}>Read and compare exact notes</button>
    {result && <>
      <label>Authenticated archive · {result.archived.bytes} bytes · SHA-256 {result.archived.sha256}
        <textarea className="document-preview" readOnly rows={8} value={result.archived.content} /></label>
      <label>Current Brain note · {result.current.bytes} bytes · SHA-256 {result.current.sha256}
        <textarea className="document-preview" readOnly rows={8} value={result.current.content} /></label>
      <button type="button" onClick={() => { setResult(undefined); setNotice(""); }}>Clear comparison</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
