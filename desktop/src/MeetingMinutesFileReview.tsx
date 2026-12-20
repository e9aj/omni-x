import { useEffect, useRef, useState } from "react";
import { buildMeetingMinutesExport, MEETING_MINUTES_FILE_LIMIT, parseMeetingMinutesFile } from "./meeting-minutes-file";
import type { MinuteItem } from "./meeting-minutes";
import { useMeetingJsonSave } from "./meeting-json-save";

export function MeetingMinutesFileReview({ title, items, source, transcript, onRestore }: {
  title: string; items: MinuteItem[]; source: string; transcript: string;
  onRestore: (title: string, items: MinuteItem[]) => boolean;
}) {
  const [exportReview, setExportReview] = useState<{ json: string; signature: string }>();
  const [confirmed, setConfirmed] = useState(false);
  const { saving, save } = useMeetingJsonSave();
  const [fileReview, setFileReview] = useState<{ json: string; transcript: string; title: string; items: MinuteItem[] }>();
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef(transcript);
  latest.current = transcript;
  useEffect(() => () => { generation.current++; }, []);
  const signature = JSON.stringify([title, items, source, transcript]);
  const exportCurrent = exportReview?.signature === signature;

  function previewExport() {
    try {
      const json = buildMeetingMinutesExport(title, items, source, transcript);
      setExportReview({ json, signature }); setConfirmed(false);
      setNotice("Review the exact JSON and its personal information before saving.");
    } catch (error) { setExportReview(undefined); setConfirmed(false); setNotice(String(error)); }
  }
  async function download() {
    if (saving || !exportReview || !exportCurrent || !confirmed) return;
    try {
      const json = buildMeetingMinutesExport(title, items, source, transcript);
      if (json !== exportReview.json) throw new Error("The minutes changed. Preview again.");
      const saved = await save(json);
      if (saved === undefined) return;
      if (saved) setExportReview(undefined);
      setConfirmed(false); setNotice(saved ? "Reviewed minutes saved as a new local file." : "Save cancelled. No file was created.");
    } catch { setConfirmed(false); setNotice("Save could not be confirmed. Check the selected destination before retrying."); }
  }
  async function choose(file?: File) {
    const ticket = ++generation.current, current = transcript;
    setFileReview(undefined); setNotice("");
    if (!file) return;
    if (file.size > MEETING_MINUTES_FILE_LIMIT) { setNotice("The minutes file exceeds 128 KiB."); return; }
    try {
      const json = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      const restored = parseMeetingMinutesFile(json, current);
      if (ticket !== generation.current || latest.current !== current) return;
      setFileReview({ json, transcript: current, ...restored });
      setNotice("Compare each saved edit with the current transcript. Restored items require fresh review.");
    } catch (error) { if (ticket === generation.current) setNotice(String(error)); }
  }
  function restore() {
    if (!fileReview || fileReview.transcript !== transcript) return;
    try {
      const restored = parseMeetingMinutesFile(fileReview.json, transcript);
      if (JSON.stringify(restored.items) !== JSON.stringify(fileReview.items) || restored.title !== fileReview.title) {
        throw new Error("The minutes preview changed. Choose the file again.");
      }
      if (!onRestore(restored.title, restored.items)) return;
      setFileReview(undefined); setNotice("Minutes reopened for fresh review. The file and transcript remain unchanged.");
    } catch (error) { setFileReview(undefined); setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Portable meeting minutes">
    <h4>Portable meeting minutes</h4>
    <p>Export checked items and the title as local JSON. The transcript and unchecked items are excluded. Reviewed text may contain personal information.</p>
    <button type="button" disabled={saving || source !== transcript || !items.some(item => item.reviewed)} onClick={previewExport}>Preview minutes JSON</button>
    {exportReview && !exportCurrent && <p role="alert">The minutes changed. Preview the export again.</p>}
    {exportReview && exportCurrent && <>
      <label>Exact minutes JSON<textarea className="document-preview" readOnly rows={10} value={exportReview.json} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed the exact JSON and its included information</label>
      <button type="button" disabled={saving || !confirmed} onClick={() => void download()}>Save reviewed minutes JSON as a new file</button>
    </>}
    {exportReview && <button type="button" disabled={saving} onClick={() => { setExportReview(undefined); setConfirmed(false); }}>Discard export preview</button>}
    <details><summary>Reopen a local minutes JSON export</summary>
      <p>Line numbers are hints and cannot establish transcript identity. Review restored items again.</p>
      <label>Minutes JSON file<input type="file" accept=".json,application/json" disabled={!transcript.trim()} onChange={event => {
        const file = event.target.files?.[0]; event.target.value = ""; void choose(file);
      }} /></label>
      {fileReview && fileReview.transcript !== transcript && <p role="alert">The transcript changed. Choose the file again.</p>}
      {fileReview && fileReview.transcript === transcript && <>
        <label>Exact selected JSON<textarea className="document-preview" readOnly rows={8} value={fileReview.json} /></label>
        <p>Title: {fileReview.title}</p>
        <ul>{fileReview.items.map(item => <li key={item.line}>{item.kind} · current line {item.line}: <q>{item.source}</q> · saved edit: <q>{item.text}</q></li>)}</ul>
        <button type="button" onClick={restore}>Reopen minutes for fresh review</button>
        <button type="button" onClick={() => setFileReview(undefined)}>Discard file preview</button>
      </>}
    </details>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
