import { useRef, useState } from "react";
import { readStudioChecklistImport, reviewedStudioChecklistImport, type ReviewedChecklistImport } from "./studio-checklist-import";
import type { ChecklistItem } from "./studio-checklist";

export function StudioChecklistImport({ disabled, onReplace }: {
  disabled: boolean; onReplace: (checklist: { title: string; items: ChecklistItem[] }) => boolean;
}) {
  const generation = useRef(0);
  const [preview, setPreview] = useState<ReviewedChecklistImport>();
  const [reviewed, setReviewed] = useState(false);
  const [notice, setNotice] = useState("");
  async function select(file?: File) {
    const ticket = ++generation.current;
    setPreview(undefined); setReviewed(false); setNotice("");
    if (!file || disabled) return;
    try {
      const result = await readStudioChecklistImport(file);
      if (ticket === generation.current) setPreview(result);
    } catch (error) { if (ticket === generation.current) setNotice(String(error)); }
  }
  function replace() {
    if (!preview || !reviewed || disabled) return;
    try {
      if (!onReplace(reviewedStudioChecklistImport(preview))) return;
      setPreview(undefined); setReviewed(false); setNotice("Checklist controls restored. Nothing was saved to Brain.");
    } catch (error) { setPreview(undefined); setReviewed(false); setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Restore local checklist">
    <h4>Restore checklist controls</h4>
    <p className="muted">Choose an unchanged Studio checklist snapshot. Review it before replacing the current controls.</p>
    <label>Local checklist file<input type="file" accept=".md,text/markdown" disabled={disabled} onChange={(event) => {
      const file = event.target.files?.[0]; event.target.value = ""; void select(file);
    }} /></label>
    {preview && <><label>Exact snapshot from {preview.filename}<textarea className="document-preview" readOnly rows={8} value={preview.text} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={disabled} onChange={(event) => setReviewed(event.target.checked)} /> I reviewed this exact snapshot.</label>
      <button type="button" disabled={disabled || !reviewed} onClick={replace}>Restore reviewed checklist</button>
      <button type="button" disabled={disabled} onClick={() => { generation.current++; setPreview(undefined); setReviewed(false); setNotice("Import discarded."); }}>Discard import</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
