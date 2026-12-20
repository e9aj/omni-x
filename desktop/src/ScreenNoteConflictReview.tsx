import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireCurrentScreenNoteConflict, reviewScreenNoteConflict, type ScreenNoteConflict } from "./screen-note-conflict";
import type { UnconfirmedScreenNote } from "./screen-note-recovery";

export default function ScreenNoteConflictReview({ note, disabled, onRelease }: {
  note: UnconfirmedScreenNote; disabled: boolean; onRelease: (note: UnconfirmedScreenNote) => boolean;
}) {
  const [review, setReview] = useState<ScreenNoteConflict>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  useEffect(() => {
    generation.current++; setReview(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [note.path, note.note_sha256, note.note_bytes]);

  async function preview() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setReview(undefined); setNotice("");
    try {
      const result = await reviewScreenNoteConflict(note, await invoke<unknown>("backend_brain_note", { path: note.path }));
      if (ticket !== generation.current || disabledRef.current) return;
      setReview(result); setNotice("Review the exact existing note before choosing whether to keep it.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The existing note could not be reviewed. The lock remains.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  async function keep() {
    if (disabled || busy || !review) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("Rechecking the existing note…");
    try {
      await requireCurrentScreenNoteConflict(note, review, await invoke<unknown>("backend_brain_note", { path: note.path }));
      if (ticket !== generation.current || disabledRef.current) return;
      if (!onRelease(note)) throw new Error("The recovery journal changed or could not be updated. The lock remains.");
      setReview(undefined); setNotice("Existing note kept. Only its recovery lock was released.");
    } catch (error) {
      if (ticket === generation.current) {
        setReview(undefined); setNotice(error instanceof Error ? error.message : "The lock remains.");
      }
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  return <details className="candidate">
    <summary>Review different existing note at {note.path}</summary>
    <p className="muted">If a different note occupies the destination, inspect it locally before releasing the recovery lock. Keeping it changes no Brain content and never retries the create.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void preview()}>Preview existing Brain note</button>
    {review && <>
      <label>Exact existing Brain note<textarea className="document-preview" readOnly value={review.content} /></label>
      <button type="button" disabled={disabled || busy} onClick={() => void keep()}>Keep existing note and release lock</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setNotice("Review discarded. The lock remains."); }}>Cancel review</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
