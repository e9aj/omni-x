import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { BackupConflictReview } from "./BackupConflictReview";
import { BackupBatchPlanFile } from "./BackupBatchPlanFile";
import { requireMissingMigrationDestinations } from "./migration-destination-preflight";
import { runBackupNoteBatch, type BackupBatchItem } from "./backup-note-batch";
import { matchesReviewedBackupPlan, planBackupNoteDestinations, type BackupDestinationPlan } from "./backup-note-destination-plan";
import { validBackupNote, verifyBackupNotePreviews, type BackupNote as Note, type BackupNotePreview as Preview } from "./backup-note-preview";
import { BackupNoteLock, classifyBackupNoteReadback, clearBackupNoteLock, isMissingBackupNote,
  readBackupNoteLock, saveBackupNoteLock, BACKUP_NOTE_LOCK_KEY } from "./backup-note-lock";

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
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(0);
  const [picked, setPicked] = useState<string[]>([]);
  const [many, setMany] = useState<Preview[]>([]);
  const [manyIndex, setManyIndex] = useState(0);
  const [manyReviewed, setManyReviewed] = useState<string[]>([]);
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
  function clearMany() {
    setPicked([]); setMany([]); setManyIndex(0); setManyReviewed([]); setFilter(""); setPage(0);
  }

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
    setBatch([]); setBatchPlan([]); setBatchConfirmed(false); clearMany(); setNotice("");
    try {
      const result = await invoke<{ notes: Note[] }>("backend_backup_notes", { action: "list", archive, passphrase });
      if (!result || !Array.isArray(result.notes) || result.notes.length > 1000 || !result.notes.every(validBackupNote) ||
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
      const [verified] = await verifyBackupNotePreviews([item], { notes: [result] });
      setPreview(verified); setNotice("Exact archived note preview verified locally.");
    } catch { setNotice("Could not verify this note. Authenticate and list the archive again."); }
    finally { setBusy(false); }
  }
  async function inspectMany() {
    const selectedNotes = picked.map((path) => notes.find((note) => note.path === path));
    if (!connected || busy || !picked.length || picked.length + batch.length > 10 ||
        selectedNotes.some((note) => !note || batch.some((entry) => entry.note.path === note.path))) return;
    const passphrase = password();
    if (!passphrase) return;
    const selectedNotesChecked = selectedNotes as Note[];
    setBusy(true); setMany([]); setManyIndex(0); setManyReviewed([]); setNotice("");
    try {
      const response = await invoke<unknown>("backend_backup_notes", {
        action: "inspect_many", archive, passphrase,
        notes: selectedNotesChecked.map(({ path, sha256 }) => ({ path, sha256 })),
      });
      const verified = await verifyBackupNotePreviews(selectedNotesChecked, response);
      setMany(verified); setNotice("Selected archived notes verified. Review each exact preview before adding it to the batch.");
    } catch { setNotice("Could not verify all selected notes. Authenticate and list the archive again."); }
    finally { setBusy(false); }
  }
  function addManyToBatch() {
    if (!many.length || !many.every((note) => manyReviewed.includes(note.path)) || many.length + batch.length > 10 ||
        many.some((note) => batch.some((entry) => entry.note.path === note.path))) return;
    setBatch((items) => [...items, ...many.map(({ path, sha256, bytes }) => ({ note: { path, sha256, bytes }, destination: "" }))]);
    setBatchPlan([]); setBatchConfirmed(false); setConfirmed(false); clearMany();
    setNotice("Reviewed notes added to the batch. Choose a new destination for each.");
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
  function reopenBatch(items: BackupBatchItem[]): boolean {
    if (busy || !connected) return false;
    if ((batch.length || picked.length || preview || many.length) &&
        !window.confirm("Replace the current unsaved recovery selection with the reviewed plan? No Brain notes will change.")) return false;
    setBatch(items); setBatchPlan([]); setBatchConfirmed(false);
    setPreview(undefined); setSelected(""); setConfirmed(false); clearMany();
    setNotice("Recovery plan reopened. Check every destination and authorise recovery separately.");
    return true;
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
            if (!listing || !Array.isArray(listing.notes) || !listing.notes.every(validBackupNote) ||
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
        setBatch([]); setBatchPlan([]); setBatchConfirmed(false); clearMany(); setNotice("");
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
        <button type="button" disabled={batch.length >= 10 || picked.includes(preview.path) || batch.some((item) => item.note.path === preview.path)} onClick={addToBatch}>Add reviewed note to batch</button></>}
      {preview && destination.trim() && <BackupConflictReview key={JSON.stringify([archive, preview.path, preview.sha256, destination.trim()])}
        archive={archive} note={preview} destination={destination.trim()} connected={connected} />}
      {notes.length > 0 && <details className="candidate">
        <summary>Select several archived notes</summary>
        <p>Preview up to ten selected notes with one passphrase entry. Review each exact note before adding it to the recovery batch.</p>
        <label>Filter archived paths<input value={filter} maxLength={100} onChange={(event) => { setFilter(event.target.value); setPage(0); }} /></label>
        {(() => {
          const matching = notes.filter((note) => note.path.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase()));
          const pageCount = Math.max(1, Math.ceil(matching.length / 30));
          return <><ul>{matching.slice(page * 30, (page + 1) * 30).map((note) => {
            const checked = picked.includes(note.path);
            const inBatch = batch.some((entry) => entry.note.path === note.path);
            return <li key={note.path}><label className="checkbox-row"><input type="checkbox" checked={checked}
              disabled={inBatch || (!checked && picked.length + batch.length >= 10)} onChange={(event) => {
                const checked = event.target.checked;
                setPicked((items) => checked ? [...items, note.path] : items.filter((path) => path !== note.path));
                setMany([]); setManyReviewed([]); setManyIndex(0); setNotice("");
              }} />{note.path}{inBatch ? " · already in batch" : ""}</label></li>;
          })}</ul><p>{matching.length} matching paths · page {page + 1} of {pageCount}</p>
            <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous paths</button>
            <button type="button" disabled={page + 1 >= pageCount} onClick={() => setPage(page + 1)}>Next paths</button></>;
        })()}
        <p>{picked.length} selected · {batch.length} already in batch</p>
        <button type="button" disabled={!connected || !picked.length || picked.length + batch.length > 10} onClick={() => void inspectMany()}>Preview selected notes together</button>
        {many.length > 0 && <>
          <label>Note to review<select value={manyIndex} onChange={(event) => setManyIndex(Number(event.target.value))}>
            {many.map((note, index) => <option key={note.path} value={index}>{note.path}{manyReviewed.includes(note.path) ? " · reviewed" : ""}</option>)}
          </select></label>
          <label>Exact archived note<textarea className="document-preview" readOnly value={many[manyIndex].content} /></label>
          <label className="checkbox-row"><input type="checkbox" checked={manyReviewed.includes(many[manyIndex].path)} onChange={(event) => {
            const path = many[manyIndex].path, checked = event.target.checked;
            setManyReviewed((items) => checked ? [...new Set([...items, path])] : items.filter((item) => item !== path));
          }} /> I reviewed this exact note.</label>
          <p>{manyReviewed.length} of {many.length} reviewed</p>
          <button type="button" disabled={!many.every((note) => manyReviewed.includes(note.path)) || many.length + batch.length > 10 ||
            many.some((note) => batch.some((entry) => entry.note.path === note.path))} onClick={addManyToBatch}>Add reviewed notes to batch</button>
        </>}
        {picked.length > 0 && <button type="button" onClick={clearMany}>Clear selection and previews</button>}
      </details>}
      {notes.length > 0 && <BackupBatchPlanFile archive={archive} listing={notes} batch={batch} onImport={reopenBatch} />}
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
          {batchPlan[index]?.status === "different" && <BackupConflictReview
            key={JSON.stringify([archive, item.note.path, item.note.sha256, item.destination.trim()])}
            archive={archive} note={item.note} destination={item.destination.trim()} connected={connected} />}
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
