import { useRef, useState } from "react";
import { readStudioMatrixImport, reviewedStudioMatrixImport, type ReviewedMatrixImport } from "./studio-matrix-import";
import type { StudioMatrix } from "./studio-matrix";

export function StudioMatrixImport({ disabled, onStage }: { disabled: boolean; onStage: (matrix: StudioMatrix) => boolean }) {
  const generation = useRef(0);
  const [preview, setPreview] = useState<ReviewedMatrixImport>();
  const [reviewed, setReviewed] = useState(false);
  const [notice, setNotice] = useState("");
  async function select(file?: File) {
    const ticket = ++generation.current;
    setPreview(undefined); setReviewed(false); setNotice("");
    if (!file || disabled) return;
    try {
      const result = await readStudioMatrixImport(file);
      if (ticket !== generation.current) return;
      setPreview(result); setNotice("Review the exact local snapshot before staging it in Studio.");
    } catch (error) { if (ticket === generation.current) setNotice(String(error)); }
  }
  function stage() {
    if (!preview || !reviewed || disabled) return;
    try {
      if (!onStage(reviewedStudioMatrixImport(preview))) return;
      setPreview(undefined); setReviewed(false); setNotice("The reviewed matrix is in the Studio controls. Nothing was saved to Brain.");
    } catch (error) { setPreview(undefined); setReviewed(false); setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Import a local Studio matrix">
    <h4>Import matrix Markdown</h4>
    <p className="muted">Choose an unchanged Studio matrix snapshot. It stays on this device and is checked before replacing the current matrix controls.</p>
    <label>Local matrix file<input type="file" accept=".md,text/markdown" disabled={disabled} onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; void select(file); }} /></label>
    {preview && <><label>Exact snapshot from {preview.filename}<textarea className="document-preview" readOnly rows={10} value={preview.text} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={disabled} onChange={(event) => setReviewed(event.target.checked)} /> I reviewed this exact snapshot.</label>
      <button type="button" disabled={disabled || !reviewed} onClick={stage}>Stage reviewed matrix</button>
      <button type="button" disabled={disabled} onClick={() => { generation.current++; setPreview(undefined); setReviewed(false); setNotice("Import preview cleared."); }}>Discard import preview</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
