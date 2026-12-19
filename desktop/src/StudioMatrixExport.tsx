import { useState } from "react";
import { renderStudioMatrixMarkdown, type StudioMatrix } from "./studio-matrix";
import { reviewedStudioMatrixExport } from "./studio-matrix-export";

export function StudioMatrixExport({ matrix, disabled }: { matrix: StudioMatrix; disabled: boolean }) {
  const [preview, setPreview] = useState("");
  const [notice, setNotice] = useState("");
  const [reviewed, setReviewed] = useState(false);
  let current = "";
  try { current = renderStudioMatrixMarkdown(matrix); } catch { /* Incomplete matrices cannot be exported. */ }
  const matches = !!preview && preview === current;
  function prepare() {
    if (disabled) return;
    try { setPreview(renderStudioMatrixMarkdown(matrix)); setReviewed(false); setNotice("Review the exact Markdown and remove private details from the matrix before downloading."); }
    catch (error) { setPreview(""); setReviewed(false); setNotice(String(error)); }
  }
  function download() {
    if (disabled || !reviewed) return;
    try {
      const text = reviewedStudioMatrixExport(preview, matrix);
      const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
      try {
        const link = document.createElement("a");
        link.href = url; link.download = "omnix-decision-matrix.md"; link.click();
      } finally { URL.revokeObjectURL(url); }
      setReviewed(false); setNotice("Download requested for the reviewed Markdown snapshot.");
    } catch (error) { setReviewed(false); setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Export decision matrix locally">
    <h4>Export matrix Markdown</h4>
    <p className="muted">Download a portable snapshot of the entered options, scores and notes. No provider is contacted and no Brain note is created.</p>
    <button type="button" disabled={disabled || !current} onClick={prepare}>Prepare exact matrix export</button>
    {matches && <><label>Exact matrix Markdown<textarea className="document-preview" readOnly rows={10} value={preview} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={disabled} onChange={(event) => setReviewed(event.target.checked)} /> I reviewed this snapshot and its private details.</label>
      <button type="button" disabled={disabled || !reviewed} onClick={download}>Download reviewed matrix</button></>}
    {preview && !matches && <p role="status">The matrix changed. Prepare a new export for review.</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
