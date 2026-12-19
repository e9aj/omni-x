import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { previewMeetingMinutesRestore, restoreReviewedMeetingMinutes, type MeetingMinutesRestorePreview } from "./meeting-minutes-restore";
import type { MinuteItem } from "./meeting-minutes";

export function MeetingMinutesBrainRestore({ transcript, onRestore }: {
  transcript: string; onRestore: (title: string, items: MinuteItem[]) => boolean;
}) {
  const [path, setPath] = useState("");
  const [preview, setPreview] = useState<MeetingMinutesRestorePreview>();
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
      const result = await previewMeetingMinutesRestore(chosen, source, read, current);
      if (current()) { setPreview(result); setNotice("Compare the saved edits with the current transcript lines. All restored items need fresh review."); }
    } catch (error) { if (current()) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function restore() {
    if (!preview || busy || preview.path !== path.trim() || preview.transcript !== transcript) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.path.trim() === preview.path && latest.current.transcript === preview.transcript;
    setBusy(true); setNotice("");
    try {
      const result = await restoreReviewedMeetingMinutes(preview, path.trim(), transcript, read, current);
      if (!current() || !onRestore(result.title, result.items)) return;
      setPreview(undefined); setNotice("Minutes restored for fresh review. The source Brain note was not changed.");
    } catch (error) { if (current()) { setPreview(undefined); setNotice(String(error)); } }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Reopen saved meeting minutes</summary>
    <p>Read an unchanged OMNI-X minutes draft from Brain. Saved line numbers are suggestions and cannot prove the original transcript identity. Compare each item with the current transcript and review it again.</p>
    <label>Minutes Brain note path<input value={path} maxLength={400} disabled={busy} onChange={(event) => {
      generation.current++; setPath(event.target.value); setPreview(undefined); setNotice("");
    }} /></label>
    <button type="button" disabled={busy || !path.trim() || !transcript.trim() || transcript.length > 20_000} onClick={() => void check()}>Preview saved minutes</button>
    {preview && preview.transcript !== transcript && <p role="alert">The transcript changed. Preview the saved minutes again.</p>}
    {preview && preview.transcript === transcript && <>
      <label>Exact saved minutes<textarea className="document-preview" readOnly rows={10} value={preview.content} /></label>
      <ul>{preview.items.map((item) => <li key={item.line}>{item.kind} · current line {item.line}: <q>{item.source}</q> · saved edit: <q>{item.text}</q></li>)}</ul>
      <button type="button" disabled={busy} onClick={() => void restore()}>Reopen minutes for fresh review</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
