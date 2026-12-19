import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { previewStudioChecklistBrain, reopenReviewedStudioChecklist, type StudioChecklistBrainPreview } from "./studio-checklist-brain";
import type { ChecklistItem } from "./studio-checklist";

export function StudioChecklistBrain({ connected, disabled, onReplace }: {
  connected: boolean; disabled: boolean; onReplace: (value: { title: string; items: ChecklistItem[] }) => boolean;
}) {
  const [path, setPath] = useState("");
  const [preview, setPreview] = useState<StudioChecklistBrainPreview>();
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ connected, disabled });
  latest.current = { connected, disabled };
  const read = (notePath: string) => invoke<unknown>("backend_brain_note", { path: notePath });

  async function check(reopen: boolean) {
    if (!connected || disabled || busy || (reopen && (!preview || !reviewed))) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.connected && !latest.current.disabled;
    setBusy(true); setNotice("");
    if (!reopen) { setPreview(undefined); setReviewed(false); }
    try {
      if (reopen && preview) {
        const value = await reopenReviewedStudioChecklist(preview, path.trim(), read, current);
        if (!current() || !onReplace(value)) return;
        setPreview(undefined); setReviewed(false);
        setNotice("Checklist controls reopened. The source Brain note remains unchanged.");
      } else {
        const value = await previewStudioChecklistBrain(path.trim(), read, current);
        if (current()) { setPreview(value); setNotice("Review the exact Brain snapshot before reopening."); }
      }
    } catch (error) {
      if (current()) { setPreview(undefined); setReviewed(false); setNotice(String(error)); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  return <section className="candidate" aria-label="Reopen a Brain checklist">
    <h4>Reopen checklist from Brain</h4>
    <p className="muted">Read an unchanged Studio checklist note. Reopening replaces the current controls after confirmation and leaves the source note unchanged.</p>
    <label>Source Brain checklist path<input value={path} maxLength={400} disabled={!connected || disabled || busy} placeholder="studio/checklist.md"
      onChange={(event) => { generation.current++; setPath(event.target.value); setPreview(undefined); setReviewed(false); setNotice(""); }} /></label>
    <button type="button" disabled={!connected || disabled || busy || !path.trim()} onClick={() => void check(false)}>{busy ? "Checking Brain note…" : "Preview Brain checklist"}</button>
    {preview && <><label>Exact snapshot from {preview.path}<textarea className="document-preview" readOnly rows={10} value={preview.text} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={!connected || disabled || busy} onChange={(event) => setReviewed(event.target.checked)} /> I reviewed this exact checklist.</label>
      <button type="button" disabled={!connected || disabled || busy || !reviewed} onClick={() => void check(true)}>Reopen reviewed checklist</button>
      <button type="button" disabled={busy} onClick={() => { generation.current++; setPreview(undefined); setReviewed(false); setNotice("Preview discarded."); }}>Discard checklist preview</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
