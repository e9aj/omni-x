import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { UnconfirmedMarkdownNote } from "./markdown-migration-recovery";
import { requireCurrentDifferentMarkdownNote, reviewDifferentMarkdownNote } from "./markdown-recovery-review";

export default function MarkdownRecoveryReview({ note, disabled, onKeep }: {
  note: UnconfirmedMarkdownNote;
  disabled: boolean;
  onKeep: (note: UnconfirmedMarkdownNote) => boolean;
}) {
  const [review, setReview] = useState<{ content: string; sha256: string }>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function inspect() {
    if (disabled || busy) return;
    setBusy(true);
    setReview(undefined);
    try {
      const result = await reviewDifferentMarkdownNote(note, await invoke<unknown>("backend_brain_note", { path: note.path }));
      setReview(result);
      setMessage("Review the existing note. Nothing has been changed.");
    } catch { setMessage("The different existing note could not be reviewed. The recovery lock remains."); }
    finally { setBusy(false); }
  }

  async function keep() {
    if (disabled || busy || !review) return;
    setBusy(true);
    try {
      await requireCurrentDifferentMarkdownNote(note, review.sha256, await invoke<unknown>("backend_brain_note", { path: note.path }));
      if (!onKeep(note)) throw new Error("Recovery changed.");
      setMessage("The existing note was kept and its recovery lock released. No note was changed.");
    } catch { setMessage("The note or recovery record changed, or could not be verified. The lock remains."); }
    finally { setReview(undefined); setBusy(false); }
  }

  return <section className="candidate" aria-label={`Markdown recovery for ${note.path}`}>
    <p>{note.path}</p>
    <button type="button" disabled={disabled || busy} onClick={() => void inspect()}>Review different existing note</button>
    {review && <>
      <label>Exact existing Brain note<textarea className="document-preview" readOnly value={review.content} /></label>
      <p className="muted">Existing SHA-256: <code>{review.sha256}</code></p>
      <p>Keeping the note releases only its recovery lock. It will not overwrite or retry the import.</p>
      <button type="button" disabled={disabled || busy} onClick={() => void keep()}>Keep existing note and release recovery lock</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setMessage("Review cancelled. The recovery lock remains."); }}>Cancel review</button>
    </>}
    {message && <p role="status">{message}</p>}
  </section>;
}
