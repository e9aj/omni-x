import { useState } from "react";
import { renderStudioMatrixMarkdown, type StudioMatrix } from "./studio-matrix";
import { reviewedStudioMatrixExport } from "./studio-matrix-export";
import { saveStudioMarkdown } from "./save-studio-markdown";

export function StudioMatrixExport({ matrix, disabled }: { matrix: StudioMatrix; disabled: boolean }) {
  const [preview, setPreview] = useState("");
  const [notice, setNotice] = useState("");
  const [reviewed, setReviewed] = useState(false);
  const [saving, setSaving] = useState(false);
  let current = "";
  try { current = renderStudioMatrixMarkdown(matrix); } catch { /* Incomplete matrices cannot be exported. */ }
  const matches = !!preview && preview === current;
  function prepare() {
    if (disabled) return;
    try { setPreview(renderStudioMatrixMarkdown(matrix)); setReviewed(false); setNotice("Review the exact Markdown and remove private details from the matrix before downloading."); }
    catch (error) { setPreview(""); setReviewed(false); setNotice(String(error)); }
  }
  async function download() {
    if (disabled || saving || !reviewed) return;
    setSaving(true); setReviewed(false);
    try {
      const text = reviewedStudioMatrixExport(preview, matrix);
      const saved = await saveStudioMarkdown("matrix", text);
      setNotice(saved ? "Reviewed matrix saved as a new local file." : "Matrix export cancelled.");
    } catch (error) { setReviewed(false); setNotice(String(error)); }
    finally { setSaving(false); }
  }
  return <section className="candidate" aria-label="Export decision matrix locally">
    <h4>Export matrix Markdown</h4>
    <p className="muted">Save a portable snapshot of the entered options, scores and notes as a new local file. No provider is contacted and no Brain note is created.</p>
    <button type="button" disabled={disabled || saving || !current} onClick={prepare}>Prepare exact matrix export</button>
    {matches && <><label>Exact matrix Markdown<textarea className="document-preview" readOnly rows={10} value={preview} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={disabled || saving} onChange={(event) => setReviewed(event.target.checked)} /> I reviewed this snapshot and its private details.</label>
      <button type="button" disabled={disabled || saving || !reviewed} onClick={() => void download()}>Save reviewed matrix</button></>}
    {preview && !matches && <p role="status">The matrix changed. Prepare a new export for review.</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
