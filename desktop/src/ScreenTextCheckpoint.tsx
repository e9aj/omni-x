import { useEffect, useRef, useState } from "react";
import { createScreenTextCheckpoint, readScreenTextCheckpoint, renderRecoveredScreenText, requirePrivatePatternFreeScreenText, SCREEN_CHECKPOINT_MAX_BYTES, type ScreenTextCheckpoint } from "./screen-text-checkpoint";
import ScreenCheckpointComparison from "./ScreenCheckpointComparison";

export default function ScreenTextCheckpointReview({ text, disabled, onStage }: {
  text: string; disabled: boolean; onStage: (content: string, title: string) => boolean;
}) {
  const [exported, setExported] = useState<ScreenTextCheckpoint | null>(null);
  const [recovered, setRecovered] = useState<ScreenTextCheckpoint | null>(null);
  const [edited, setEdited] = useState("");
  const [exportConsent, setExportConsent] = useState(false);
  const [restoreConsent, setRestoreConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const currentText = useRef(text);
  currentText.current = text;
  useEffect(() => () => { generation.current++; }, []);
  useEffect(() => { setExported(null); setExportConsent(false); }, [text]);

  async function prepareExport() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setExported(null); setExportConsent(false); setNotice("");
    try {
      const checkpoint = await createScreenTextCheckpoint(text);
      if (ticket !== generation.current || currentText.current !== text) return;
      setExported(checkpoint); setNotice("Review the exact text before downloading the checkpoint.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "Checkpoint could not be prepared.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  async function selectFile(file: File | undefined) {
    const ticket = ++generation.current;
    setRecovered(null); setEdited(""); setRestoreConsent(false); setNotice("");
    setBusy(false);
    if (!file || disabled) return;
    setBusy(true);
    try {
      if (!file.size || file.size > SCREEN_CHECKPOINT_MAX_BYTES) throw new Error("Checkpoint file exceeds the size limit or is empty.");
      const checkpoint = await readScreenTextCheckpoint(new Uint8Array(await file.arrayBuffer()));
      if (ticket !== generation.current) return;
      setRecovered(checkpoint); setEdited(checkpoint.text);
      setNotice("Checkpoint integrity matched. Its origin and accuracy remain unverified. Review and remove private details before staging.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "Checkpoint could not be read.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  function download() {
    if (disabled || !exported || !exportConsent || exported.text !== currentText.current) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(exported, null, 2)], { type: "application/json;charset=utf-8" }));
    try {
      const link = document.createElement("a"); link.href = url; link.download = "omnix-screen-text-checkpoint.json"; link.click();
      setNotice("Local checkpoint download requested. Check your chosen download location.");
    } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); setExportConsent(false); }
  }

  let canStage = false;
  if (recovered) { try { requirePrivatePatternFreeScreenText(edited); canStage = true; } catch { /* Review or remove private patterns first. */ } }

  return <details className="candidate">
    <summary>Export or recover reviewed screenshot text</summary>
    <p className="muted">A checkpoint contains text only. It can be kept locally and reopened after a restart. No image is included, and nothing is sent to a provider. Files are unencrypted and may contain private details. Pattern checks cannot detect every sensitive value.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Local text checkpoint</legend>
      <button type="button" disabled={!text.trim()} onClick={() => void prepareExport()}>Prepare current text for export</button>
      {exported && exported.text === text && <>
        <label>Exact checkpoint text<textarea className="document-preview" readOnly value={exported.text} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={exportConsent} onChange={(event) => setExportConsent(event.target.checked)} /> I reviewed the entire text and intend to save it unencrypted.</label>
        <button type="button" disabled={!exportConsent} onClick={download}>Download reviewed text checkpoint</button>
        <button type="button" onClick={() => { setExported(null); setExportConsent(false); }}>Discard export preview</button>
      </>}
      <label>Choose a local text checkpoint<input type="file" accept=".json,application/json" onChange={(event) => {
        const file = event.target.files?.[0]; event.target.value = ""; void selectFile(file);
      }} /></label>
      {recovered && <>
        <label>Review or redact recovered text<textarea className="document-preview" maxLength={20_000} value={edited} onChange={(event) => { setEdited(event.target.value); setRestoreConsent(false); }} /></label>
        {!canStage && <p role="status">Remove possible private patterns and ensure the text is valid before staging.</p>}
        <label className="checkbox-row"><input type="checkbox" checked={restoreConsent} onChange={(event) => setRestoreConsent(event.target.checked)} /> I reviewed the exact recovered text for accuracy and privacy.</label>
        <button type="button" disabled={!canStage || !restoreConsent} onClick={() => {
          if (disabled || !restoreConsent || !canStage) return;
          try { if (onStage(renderRecoveredScreenText(edited), "Recovered screenshot text")) { setRestoreConsent(false); setNotice("Recovered text staged as an unsaved Studio draft. Nothing was sent or saved."); } }
          catch (error) { setNotice(error instanceof Error ? error.message : "Recovered text could not be staged."); }
        }}>Open reviewed recovery in Studio</button>
        <ScreenCheckpointComparison baseline={edited} current={text} disabled={disabled || busy} onStage={onStage} />
        <button type="button" onClick={() => { setRecovered(null); setEdited(""); setRestoreConsent(false); setNotice("Recovered text cleared from this view."); }}>Clear recovered text</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
