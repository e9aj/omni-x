import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { previewStudioMatrixBrain, reopenReviewedStudioMatrix, type StudioMatrixBrainPreview } from "./studio-matrix-brain";
import type { StudioMatrix } from "./studio-matrix";

export function StudioMatrixBrain({ connected, disabled, onStage }: {
  connected: boolean; disabled: boolean; onStage: (matrix: StudioMatrix) => boolean;
}) {
  const [path, setPath] = useState("");
  const [preview, setPreview] = useState<StudioMatrixBrainPreview>();
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ connected, disabled });
  latest.current = { connected, disabled };
  const read = (notePath: string) => invoke<unknown>("backend_brain_note", { path: notePath });
  async function check() {
    if (!connected || disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.connected && !latest.current.disabled;
    setBusy(true); setPreview(undefined); setReviewed(false); setNotice("");
    try {
      const result = await previewStudioMatrixBrain(path.trim(), read, current);
      if (current()) { setPreview(result); setNotice("Review the exact Brain snapshot before reopening its controls."); }
    } catch (error) { if (current()) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function reopen() {
    if (!preview || !reviewed || !connected || disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.connected && !latest.current.disabled;
    setBusy(true); setNotice("");
    try {
      const matrix = await reopenReviewedStudioMatrix(preview, path.trim(), read, current);
      if (!current()) return;
      if (!onStage(matrix)) return;
      setPreview(undefined); setReviewed(false); setNotice("Matrix reopened in the controls. The source Brain note remains unchanged.");
    } catch (error) {
      if (current()) { setPreview(undefined); setReviewed(false); setNotice(String(error)); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section className="candidate" aria-label="Reopen a Brain decision matrix">
    <h4>Reopen matrix from Brain</h4>
    <p className="muted">Read an unchanged Studio matrix note on this device. Reopening replaces the current matrix controls after confirmation and leaves the source note unchanged.</p>
    <label>Source Brain note path<input value={path} maxLength={400} disabled={!connected || disabled || busy} placeholder="studio/decision-matrix.md"
      onChange={(event) => { generation.current++; setPath(event.target.value); setPreview(undefined); setReviewed(false); setNotice(""); }} /></label>
    <button type="button" disabled={!connected || disabled || busy || !path.trim()} onClick={() => void check()}>{busy ? "Checking Brain note…" : "Preview Brain matrix"}</button>
    {preview && <><label>Exact snapshot from {preview.path}<textarea className="document-preview" readOnly rows={10} value={preview.text} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={!connected || disabled || busy} onChange={(event) => setReviewed(event.target.checked)} /> I reviewed this exact matrix.</label>
      <button type="button" disabled={!connected || disabled || busy || !reviewed} onClick={() => void reopen()}>Reopen reviewed matrix</button>
      <button type="button" disabled={busy} onClick={() => { generation.current++; setPreview(undefined); setReviewed(false); setNotice("Preview discarded."); }}>Discard matrix preview</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
