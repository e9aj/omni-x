import { useEffect, useRef, useState } from "react";
import { MEETING_ACTION_FILE_LIMIT, parseMeetingActionFile } from "./meeting-action-file";
import type { MeetingAction } from "./meeting-action-register";

export function MeetingActionsFileRestore({ transcript, onRestore }: {
  transcript: string; onRestore: (items: MeetingAction[]) => boolean;
}) {
  const [preview, setPreview] = useState<{ text: string; transcript: string; items: MeetingAction[] }>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const latest = useRef(transcript);
  latest.current = transcript;
  useEffect(() => () => { generation.current++; }, []);

  async function choose(file?: File) {
    const ticket = ++generation.current;
    const source = transcript;
    setPreview(undefined); setNotice(""); setBusy(false);
    if (!file) return;
    if (file.size > MEETING_ACTION_FILE_LIMIT) { setNotice("The action file exceeds 32 KB."); return; }
    setBusy(true);
    try {
      const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      const items = parseMeetingActionFile(text, source);
      if (ticket !== generation.current || latest.current !== source) return;
      setPreview({ text, transcript: source, items });
      setNotice("Compare the exported actions with the current transcript before reopening.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The action file could not be read.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  function restore() {
    if (!preview || preview.transcript !== transcript) return;
    try {
      const items = parseMeetingActionFile(preview.text, transcript);
      if (JSON.stringify(items) !== JSON.stringify(preview.items)) throw new Error("The action preview changed.");
      if (!onRestore(items)) return;
      setPreview(undefined);
      setNotice("Actions reopened for fresh review. The file and transcript remain unchanged.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  return <details className="candidate">
    <summary>Reopen a local action JSON export</summary>
    <p>Choose an OMNI-X action export up to 32 KB. Source line numbers are hints, not proof of transcript identity. Nothing is sent or saved.</p>
    <label>Action JSON file<input type="file" accept=".json,application/json" disabled={!transcript.trim() || busy}
      onChange={event => { const file = event.target.files?.[0]; event.target.value = ""; void choose(file); }} /></label>
    {preview && preview.transcript !== transcript && <p role="alert">The transcript changed. Choose the file again.</p>}
    {preview && preview.transcript === transcript && <>
      <label>Exact selected JSON<textarea className="document-preview" rows={8} readOnly value={preview.text} /></label>
      <ul>{preview.items.map(item => <li key={item.line}>Current line {item.line}: <q>{item.source}</q> · imported action: <q>{item.action}</q> · owner {item.owner || "Unspecified"} · due {item.due || "Unspecified"}</li>)}</ul>
      <button type="button" onClick={restore}>Reopen actions for fresh review</button>
      {" "}<button type="button" onClick={() => setPreview(undefined)}>Discard file preview</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
