import { useRef, useState } from "react";
import { buildVoiceTranscriptFile, parseVoiceTranscriptFile, VOICE_TRANSCRIPT_FILE_LIMIT, type PortableVoiceTranscript } from "./voice-transcript-file";
import { VoiceImportedTranscriptMerge } from "./VoiceImportedTranscriptMerge";
import { useMeetingJsonSave } from "./meeting-json-save";

export function VoiceTranscriptFileReview({ title, transcript, disabled, onRestore }: {
  title: string; transcript: string; disabled: boolean; onRestore: (value: PortableVoiceTranscript) => void;
}) {
  const [exportPreview, setExportPreview] = useState<{ json: string; title: string; transcript: string }>();
  const [exportConfirmed, setExportConfirmed] = useState(false);
  const { saving, save } = useMeetingJsonSave();
  const [filePreview, setFilePreview] = useState<{ json: string; value: PortableVoiceTranscript; title: string; transcript: string }>();
  const [restoreConfirmed, setRestoreConfirmed] = useState(false);
  const [undo, setUndo] = useState<{ before: PortableVoiceTranscript; after: PortableVoiceTranscript }>();
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ title, transcript });
  latest.current = { title, transcript };
  const exportCurrent = !!exportPreview && exportPreview.title === title && exportPreview.transcript === transcript;
  const fileCurrent = !!filePreview && filePreview.title === title && filePreview.transcript === transcript;

  function previewExport() {
    if (disabled) return;
    try {
      const json = buildVoiceTranscriptFile({ title, transcript });
      setExportPreview({ json, title, transcript }); setExportConfirmed(false);
      setNotice("Review the exact JSON. It includes the full transcript and may contain personal information.");
    } catch (error) { setExportPreview(undefined); setNotice(String(error)); }
  }
  async function download() {
    if (disabled || saving || !exportPreview || !exportCurrent || !exportConfirmed) return;
    try {
      const json = buildVoiceTranscriptFile({ title, transcript });
      if (json !== exportPreview.json) throw new Error("The transcript changed. Preview again.");
      const saved = await save(json);
      if (saved === undefined) return;
      if (saved) setExportPreview(undefined);
      setExportConfirmed(false); setNotice(saved ? "Reviewed transcript saved as a new local file." : "Save cancelled. No file was created.");
    } catch { setExportConfirmed(false); setNotice("Save could not be confirmed. Check the selected destination before retrying."); }
  }
  async function choose(file?: File) {
    const ticket = ++generation.current, before = { title, transcript };
    setFilePreview(undefined); setRestoreConfirmed(false); setNotice("");
    if (!file || disabled) return;
    if (file.size > VOICE_TRANSCRIPT_FILE_LIMIT) { setNotice("The transcript file exceeds 128 KiB."); return; }
    try {
      const json = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      const value = parseVoiceTranscriptFile(json);
      if (ticket !== generation.current || latest.current.title !== before.title || latest.current.transcript !== before.transcript) return;
      setFilePreview({ json, value, ...before });
      setNotice("Compare the selected transcript with your current text before replacing it.");
    } catch (error) { if (ticket === generation.current) setNotice(String(error)); }
  }
  function restore() {
    if (disabled || !filePreview || !fileCurrent || !restoreConfirmed || undo) return;
    try {
      const value = parseVoiceTranscriptFile(filePreview.json);
      if (value.title !== filePreview.value.title || value.transcript !== filePreview.value.transcript) throw new Error("Preview changed.");
      setUndo({ before: { title, transcript }, after: value }); onRestore(value);
      setFilePreview(undefined); setRestoreConfirmed(false); setNotice("Transcript reopened locally. Nothing was sent or saved. Undo is available while the text remains unchanged.");
    } catch { setFilePreview(undefined); setNotice("The preview changed. Choose the file again."); }
  }
  function reverse() {
    if (disabled || !undo || title !== undo.after.title || transcript !== undo.after.transcript) return;
    onRestore(undo.before); setUndo(undefined); setNotice("Previous local transcript restored.");
  }
  function merge(text: string): boolean {
    if (disabled || !filePreview || !fileCurrent || undo ||
        latest.current.title !== title || latest.current.transcript !== transcript) return false;
    const value = { title, transcript: text };
    setUndo({ before: { title, transcript }, after: value }); onRestore(value);
    setFilePreview(undefined); setRestoreConfirmed(false);
    setNotice("Reviewed transcript changes applied locally. The current title was kept. Undo is available while the text remains unchanged.");
    return true;
  }
  return <details className="candidate">
    <summary>Transfer or recover a local voice transcript</summary>
    <p>Transcript files contain the full title and text, potentially including personal information. Store them securely. No audio, file paths or device details are included.</p>
    <fieldset disabled={disabled || saving}><legend>Local transcript file</legend>
      <button type="button" disabled={!title.trim() || !transcript.trim()} onClick={previewExport}>Preview transcript export</button>
      {exportPreview && !exportCurrent && <p role="alert">The transcript changed. Preview the export again.</p>}
      {exportPreview && exportCurrent && <>
        <label>Exact export JSON<textarea readOnly rows={8} value={exportPreview.json} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={exportConfirmed} onChange={event => setExportConfirmed(event.target.checked)} /> I reviewed the full transcript and personal information</label>
        <button type="button" disabled={saving || !exportConfirmed} onClick={() => void download()}>Save reviewed transcript as a new file</button>
      </>}
      <label>Choose a transcript JSON file<input type="file" accept=".json,application/json" onChange={event => {
        const file = event.target.files?.[0]; event.target.value = ""; void choose(file);
      }} /></label>
      {filePreview && !fileCurrent && <p role="alert">The current transcript changed. Choose the file again.</p>}
      {filePreview && fileCurrent && <>
        <p>Current title: {title}</p><label>Current transcript<textarea readOnly rows={5} value={transcript} /></label>
        <p>Selected title: {filePreview.value.title}</p><label>Selected transcript<textarea readOnly rows={5} value={filePreview.value.transcript} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={restoreConfirmed} onChange={event => setRestoreConfirmed(event.target.checked)} /> I reviewed and want to replace the current local transcript and title</label>
        <button type="button" disabled={!restoreConfirmed || !!undo} onClick={restore}>Replace with reviewed transcript</button>
        <VoiceImportedTranscriptMerge current={transcript} imported={filePreview.value.transcript}
          disabled={disabled || !!undo} onApply={merge} />
        <button type="button" onClick={() => { setFilePreview(undefined); setRestoreConfirmed(false); }}>Discard selected file</button>
      </>}
      {undo && <><button type="button" disabled={title !== undo.after.title || transcript !== undo.after.transcript} onClick={reverse}>Undo transcript replacement</button>
        <button type="button" onClick={() => setUndo(undefined)}>Forget replacement checkpoint</button></>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
