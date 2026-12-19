import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireMissingMigrationDestinations } from "./migration-destination-preflight";
import { runBackupNoteBatch, type BackupBatchItem } from "./backup-note-batch";
import { matchesReviewedBackupPlan, planBackupNoteDestinations, type BackupDestinationPlan } from "./backup-note-destination-plan";
import { BackupNoteLock, classifyBackupNoteReadback, clearBackupNoteLock, isMissingBackupNote,
  readBackupNoteLock, saveBackupNoteLock, BACKUP_NOTE_LOCK_KEY } from "./backup-note-lock";

type Note = { path: string; sha256: string; bytes: number };
type Preview = Note & { content: string };
const hashPattern = /^[a-f0-9]{64}$/;
function validNote(note: Note): boolean {
  return !!note && typeof note.path === "string" && note.path.length > 0 && note.path.length <= 400 &&
    typeof note.sha256 === "string" && hashPattern.test(note.sha256) &&
    Number.isInteger(note.bytes) && note.bytes >= 0 && note.bytes <= 500_000;
}
async function digest(content: string): Promise<string> {
  if (!globalThis.crypto?.subtle) throw new Error("Local verification is unavailable.");
  const hash = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(content));
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function BackupNoteRecovery({ connected }: { connected: boolean }) {
  const [archive, setArchive] = useState("");
  const [notes, setNotes] = useState<Note[]>([]);
  const [selected, setSelected] = useState("");
  const [preview, setPreview] = useState<Preview>();
  const [destination, setDestination] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [batch, setBatch] = useState<BackupBatchItem[]>([]);
  const [batchConfirmed, setBatchConfirmed] = useState(false);
  const [batchPlan, setBatchPlan] = useState<BackupDestinationPlan[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [initial] = useState(() => {
    try { return { lock: readBackupNoteLock(localStorage), unreadable: false }; }
    catch { return { lock: undefined, unreadable: true }; }
  });
  const [lock, setLock] = useState<BackupNoteLock | undefined>(initial.lock);
  const [unreadable, setUnreadable] = useState(initial.unreadable);
  const [different, setDifferent] = useState(false);
  const passwordRef = useRef<HTMLInputElement>(null);

  function password(): string | undefined {
    const field = passwordRef.current;
    if (!field || !field.reportValidity()) return undefined;
    const value = field.value;
    field.value = "";
    return value;
  }
  async function list() {
    const passphrase = password();
    if (!passphrase || busy || !connected) return;
    setBusy(true); setNotes([]); setSelected(""); setPreview(undefined); setConfirmed(false);
    setBatch([]); setBatchPlan([]); setBatchConfirmed(false); setNotice("");
    try {
      const result = await invoke<{ notes: Note[] }>("backend_backup_notes", { action: "list", archive, passphrase });
      if (!result || !Array.isArray(result.notes) || result.notes.length > 1000 || !result.notes.every(validNote) ||
          new Set(result.notes.map((note) => note.path)).size !== result.notes.length) throw new Error("Invalid archive listing.");
      setNotes(result.notes);
      setNotice(result.notes.length ? "Archive authenticated. Choose a note to preview." : "This archive contains no Brain notes.");
    } catch { setNotice("Could not authenticate or list the archive."); }
    finally { setBusy(false); }
  }
  async function inspect() {
    const item = notes.find((note) => note.path === selected);
    if (!item || busy || !connected) return;
    const passphrase = password();
    if (!passphrase) return;
    setBusy(true); setPreview(undefined); setConfirmed(false); setNotice("");
    try {
      const result = await invoke<Preview>("backend_backup_notes", {
        action: "inspect", archive, passphrase, notePath: item.path, noteSha256: item.sha256,
      });
      if (!validNote(result) || result.path !== item.path || result.sha256 !== item.sha256 || result.bytes !== item.bytes ||
          typeof result.content !== "string" || new TextEncoder().encode(result.content).length !== item.bytes ||
          await digest(result.content) !== item.sha256) throw new Error("Invalid preview.");
      setPreview(result); setNotice("Exact archived note preview verified locally.");
    } catch { setNotice("Could not verify this note. Authenticate and list the archive again."); }
    finally { setBusy(false); }
  }
  async function createVerified(note: Note, target: string, passphrase: string) {
    const pending = { destination: target, sha256: note.sha256, bytes: note.bytes };
    saveBackupNoteLock(localStorage, pending);
    setLock(pending);
    const result = await invoke<Note>("backend_backup_notes", {
      action: "restore", archive, passphrase, notePath: note.path, noteSha256: note.sha256, destination: target, confirmed: true,
    });
    if (!result || result.path !== target || result.sha256 !== pending.sha256 || result.bytes !== pending.bytes ||
        await classifyBackupNoteReadback(pending, await invoke<unknown>("backend_brain_note", { path: target })) !== "match") {
      throw new Error("Unconfirmed recovery.");
    }
    clearBackupNoteLock(localStorage, pending);
    setLock(undefined);
  }
  async function restore() {
    if (!preview || !confirmed || !destination.trim() || busy || !connected || lock || unreadable) return;
    const passphrase = password();
    if (!passphrase) return;
    const target = destination.trim();
    setBusy(true); setNotice(""); setConfirmed(false);
    try {
      await requireMissingMigrationDestinations([target], (path) => invoke<unknown>("backend_brain_note", { path }));
      await createVerified(preview, target, passphrase);
      setPreview(undefined); setNotice("The new Brain note was created and its exact content verified.");
    } catch (error) {
      try { setLock(readBackupNoteLock(localStorage)); } catch { setUnreadable(true); }
      setNotice("Recovery stopped. Check the destination and any unconfirmed recovery lock before trying again.");
    } finally { setBusy(false); }
  }
  function addToBatch() {
    if (!preview || batch.length >= 10 || batch.some((item) => item.note.path === preview.path)) return;
    const { content: _content, ...note } = preview;
    setBatch((items) => [...items, { note, destination: "" }]);
    setBatchPlan([]); setBatchConfirmed(false); setConfirmed(false); setPreview(undefined); setSelected("");
    setNotice("Reviewed note added to the batch. Choose its new destination.");
  }
  const readDestination = (path: string) => invoke<unknown>("backend_brain_note", { path });
  async function reviewBatch() {
    if (!batch.length || batch.some((item) => !item.destination.trim()) || busy || !connected) return;
    setBusy(true); setBatchPlan([]); setBatchConfirmed(false); setNotice("");
    try {
      const plan = await planBackupNoteDestinations(
        batch.map((item) => ({ ...item, destination: item.destination.trim() })), readDestination);
      setBatchPlan(plan);
      setNotice(plan.some((entry) => entry.status === "different")
        ? "A destination contains different content. Choose another destination before recovery."
        : "Destinations checked locally. Review the results before authorising recovery.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Destinations could not be checked.");
    } finally { setBusy(false); }
  }
  async function restoreBatch() {
    if (!batch.length || !batchConfirmed || batch.some((item) => !item.destination.trim()) ||
        !batchPlan.length || batchPlan.some((entry) => entry.status === "different") ||
        busy || !connected || lock || unreadable) return;
    const passphrase = password();
    if (!passphrase) return;
    const planned = batch.map((item) => ({ ...item, destination: item.destination.trim() }));
    setBusy(true); setBatchConfirmed(false); setNotice("");
    try {
      let preflightError = "";
      let identical = 0;
      const result = await runBackupNoteBatch(planned,
        async () => {
          try {
            const listing = await invoke<{ notes: Note[] }>("backend_backup_notes", { action: "list", archive, passphrase });
            if (!listing || !Array.isArray(listing.notes) || !listing.notes.every(validNote) ||
                planned.some((item) => !listing.notes.some((note) => note.path === item.note.path &&
                  note.sha256 === item.note.sha256 && note.bytes === item.note.bytes))) {
              throw new Error("The archive no longer matches the reviewed notes.");
            }
            const current = await planBackupNoteDestinations(planned, readDestination);
            if (!matchesReviewedBackupPlan(batchPlan, current)) {
              throw new Error("Destinations changed since review. Check them again.");
            }
          } catch (error) {
            preflightError = error instanceof Error ? error.message : "The archive or destinations could not be checked.";
            throw error;
          }
        },
        async (item) => {
          const index = planned.indexOf(item);
          if (batchPlan[index]?.status === "identical") {
            const current = await planBackupNoteDestinations([item], readDestination);
            if (!matchesReviewedBackupPlan([batchPlan[index]], current)) throw new Error("Destination changed.");
            ++identical;
          } else {
            await createVerified(item.note, item.destination, passphrase);
          }
        });
      setBatch((items) => items.slice(result.completed));
      setBatchPlan([]);
      if (result.stopped) {
        try { setLock(readBackupNoteLock(localStorage)); } catch { setUnreadable(true); }
        setNotice(preflightError
          ? `No notes were created. ${preflightError}`
          : `Stopped after ${result.completed} of ${planned.length} notes were verified. Remaining notes were not retried. Check any recovery lock and destinations before continuing.`);
      } else setNotice(`Created and verified ${result.completed - identical} new Brain notes; ${identical} identical notes were kept unchanged.`);
    } catch { setNotice("Batch selection was invalid. No recovery was attempted."); }
    finally { setBusy(false); }
  }
  async function check() {
    if (!lock || busy || !connected) return;
    setBusy(true); setDifferent(false); setNotice("");
    try {
      const comparison = await classifyBackupNoteReadback(lock, await invoke<unknown>("backend_brain_note", { path: lock.destination }));
      if (comparison === "different") {
        setDifferent(true); setNotice("A different note exists at the destination. It will be kept unchanged.");
      } else {
        clearBackupNoteLock(localStorage, lock); setLock(undefined);
        setBatch((items) => items.filter((item) => item.destination.trim() !== lock.destination || item.note.sha256 !== lock.sha256));
        setBatchPlan([]); setBatchConfirmed(false);
        setNotice("Authenticated readback matched the archived note. Recovery is confirmed.");
      }
    } catch (error) {
      if (isMissingBackupNote(error)) {
        try { clearBackupNoteLock(localStorage, lock); setLock(undefined); setNotice("The destination is absent. The recovery lock was cleared."); }
        catch { setNotice("The recovery lock could not be cleared."); }
      } else setNotice("The destination could not be checked. The recovery lock remains.");
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Recover individual Brain notes">
    <h4>Recover individual Brain notes</h4>
    <p>Authenticate a portable archive, preview one note and create a new Brain note. Existing notes are never overwritten. The database is not restored by this action.</p>
    <fieldset disabled={busy}>
      <label>Encrypted archive path<input maxLength={400} value={archive} onChange={(event) => {
        setArchive(event.target.value); setNotes([]); setSelected(""); setPreview(undefined); setConfirmed(false);
        setBatch([]); setBatchPlan([]); setBatchConfirmed(false); setNotice("");
      }} /></label>
      <label>Archive passphrase for each action<input ref={passwordRef} type="password" autoComplete="off" minLength={12} maxLength={1024} /></label>
      <button type="button" disabled={!connected || !archive.trim()} onClick={() => void list()}>Authenticate and list notes</button>
      {notes.length > 0 && <><label>Archived Brain note<select value={selected} onChange={(event) => {
        setSelected(event.target.value); setPreview(undefined); setConfirmed(false);
      }}><option value="">Choose a note</option>{notes.map((note) => <option key={note.path} value={note.path}>{note.path}</option>)}</select></label>
        <button type="button" disabled={!connected || !selected} onClick={() => void inspect()}>Preview selected note</button></>}
      {preview && <><label>Exact archived note<textarea className="document-preview" readOnly value={preview.content} /></label>
        <label>New Brain destination<input maxLength={400} value={destination} onChange={(event) => { setDestination(event.target.value); setConfirmed(false); }} placeholder="recovered/note.md" /></label>
        <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> Create this exact note at the new destination</label>
        <button type="button" disabled={!connected || !confirmed || !destination.trim() || !!lock || unreadable} onClick={() => void restore()}>Recover and verify note</button>
        <button type="button" disabled={batch.length >= 10 || batch.some((item) => item.note.path === preview.path)} onClick={addToBatch}>Add reviewed note to batch</button></>}
      {batch.length > 0 && <section aria-label="Reviewed recovery batch">
        <h5>Reviewed notes for batch recovery</h5>
        <p>Choose a unique destination for each note. Identical notes can be kept unchanged. Different notes are never overwritten. Recovery stops at the first unverified outcome.</p>
        {batch.map((item, index) => <div key={item.note.path}>
          <label>{item.note.path} · new Brain destination<input maxLength={400} value={item.destination} onChange={(event) => {
            const value = event.target.value;
            setBatch((items) => items.map((entry, position) => position === index ? { ...entry, destination: value } : entry));
            setBatchPlan([]); setBatchConfirmed(false);
          }} /></label>
          {batchPlan[index] && <p>Destination status · {batchPlan[index].status}</p>}
          <button type="button" onClick={() => { setBatch((items) => items.filter((_, position) => position !== index)); setBatchPlan([]); setBatchConfirmed(false); }}>Remove from batch</button>
        </div>)}
        <button type="button" disabled={!connected || batch.some((item) => !item.destination.trim())} onClick={() => void reviewBatch()}>Check destinations</button>
        <label className="checkbox-row"><input type="checkbox" checked={batchConfirmed} disabled={!batchPlan.length || batchPlan.some((entry) => entry.status === "different")} onChange={(event) => setBatchConfirmed(event.target.checked)} /> Create missing notes and keep identical notes unchanged</label>
        <button type="button" disabled={!connected || !batchConfirmed || !batchPlan.length || batchPlan.some((entry) => entry.status === "different") || !!lock || unreadable}
          onClick={() => void restoreBatch()}>Recover and verify batch</button>
      </section>}
    </fieldset>
    {lock && <div role="alert"><p>Unconfirmed recovery destination: {lock.destination}</p>
      <button type="button" disabled={!connected || busy} onClick={() => void check()}>Check exact destination</button>
      {different && <button type="button" disabled={busy} onClick={() => {
        try { clearBackupNoteLock(localStorage, lock); setLock(undefined); setDifferent(false); setNotice("Existing note kept. Recovery lock cleared."); }
        catch { setNotice("Recovery lock could not be cleared."); }
      }}>Keep existing note and clear recovery lock</button>}
    </div>}
    {unreadable && <div role="alert"><p>Recovery metadata is unreadable. Inspect Brain before discarding it.</p>
      <button type="button" onClick={() => {
        if (!window.confirm("Discard unreadable recovery metadata after inspecting Brain? No Brain notes will be deleted.")) return;
        try { localStorage.removeItem(BACKUP_NOTE_LOCK_KEY); setUnreadable(false); setNotice("Unreadable recovery metadata discarded."); }
        catch { setNotice("Recovery metadata could not be discarded."); }
      }}>Discard unreadable recovery metadata</button></div>}
    <p role="status">{notice}</p>
  </section>;
}
