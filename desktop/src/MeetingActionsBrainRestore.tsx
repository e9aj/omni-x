import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { MeetingAction } from "./meeting-action-register";
import { previewMeetingActionRestore, restoreReviewedMeetingActions, type MeetingActionRestorePreview } from "./meeting-action-restore";

export function MeetingActionsBrainRestore({ transcript, onRestore }: {
  transcript: string; onRestore: (items: MeetingAction[]) => boolean;
}) {
  const [path, setPath] = useState("");
  const [preview, setPreview] = useState<MeetingActionRestorePreview>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ path, transcript });
  latest.current = { path, transcript };
  const read = (notePath: string) => invoke<unknown>("backend_brain_note", { path: notePath });
  async function check() {
    if (busy) return;
    const ticket = ++generation.current, chosen = path.trim(), source = transcript;
    const current = () => ticket === generation.current && latest.current.path.trim() === chosen && latest.current.transcript === source;
    setBusy(true); setPreview(undefined); setNotice("");
    try {
      const result = await previewMeetingActionRestore(chosen, source, read, current);
      if (current()) { setPreview(result); setNotice("Compare each saved edit with the current source line before reviewing it again."); }
    } catch (error) { if (current()) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function restore() {
    if (!preview || busy || preview.path !== path.trim() || preview.transcript !== transcript) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.path.trim() === preview.path && latest.current.transcript === preview.transcript;
    setBusy(true); setNotice("");
    try {
      const items = await restoreReviewedMeetingActions(preview, path.trim(), transcript, read, current);
      if (!current() || !onRestore(items)) return;
      setPreview(undefined); setNotice("Actions restored for fresh review. The Brain note remains unchanged.");
    } catch (error) { if (current()) { setPreview(undefined); setNotice(String(error)); } }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Reopen saved meeting actions</summary>
    <p>Read an unchanged OMNI-X action register from Brain. Saved line numbers are suggestions and do not prove transcript identity. Each action needs fresh review.</p>
    <label>Action register Brain note path<input value={path} maxLength={400} disabled={busy} onChange={event => {
      generation.current++; setPath(event.target.value); setPreview(undefined); setNotice("");
    }} /></label>
    <button type="button" disabled={busy || !path.trim() || !transcript.trim() || transcript.length > 20_000} onClick={() => void check()}>Preview saved actions</button>
    {preview && preview.transcript !== transcript && <p role="alert">The transcript changed. Preview the saved actions again.</p>}
    {preview && preview.transcript === transcript && <>
      <label>Exact saved action register<textarea className="document-preview" readOnly rows={10} value={preview.content} /></label>
      <ul>{preview.items.map(item => <li key={item.line}>Current line {item.line}: <q>{item.source}</q> · saved action: <q>{item.action}</q> · owner {item.owner || "Unspecified"} · due {item.due || "Unspecified"}</li>)}</ul>
      <button type="button" disabled={busy} onClick={() => void restore()}>Reopen actions for fresh review</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
