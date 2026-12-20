import { useState } from "react";
import { previewStudioChecklist, reviewedStudioChecklist, type ChecklistItem, type ChecklistPreview } from "./studio-checklist";
import { StudioChecklistImport } from "./StudioChecklistImport";
import { StudioChecklistBrain } from "./StudioChecklistBrain";
import { StudioChecklistCarry } from "./StudioChecklistCarry";
import { StudioChecklistChanges } from "./StudioChecklistChanges";
import { saveStudioMarkdown } from "./save-studio-markdown";

export function StudioChecklist({ connected, disabled, onStage }: { connected: boolean; disabled: boolean; onStage: (content: string, title: string) => boolean }) {
  const [title, setTitle] = useState("Local checklist");
  const [items, setItems] = useState<ChecklistItem[]>([{ text: "", done: false }]);
  const [preview, setPreview] = useState<ChecklistPreview>();
  const [notice, setNotice] = useState("");
  const [exportReviewed, setExportReviewed] = useState(false);
  const [saving, setSaving] = useState(false);
  const completed = items.filter((item) => item.done).length;
  function change(next: ChecklistItem[]) { setItems(next); setPreview(undefined); setExportReviewed(false); setNotice(""); }
  function review() {
    try { setPreview(previewStudioChecklist(title, items)); setExportReviewed(false); setNotice("Review the exact Markdown before staging or saving it."); }
    catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  function stage() {
    if (!preview || disabled) return;
    try {
      const checked = reviewedStudioChecklist(preview, title, items);
      if (onStage(checked.text, checked.title)) setNotice("Checklist staged in the Studio editor as an unsaved draft.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  async function download() {
    if (!preview || disabled || saving || !exportReviewed) return;
    setSaving(true); setExportReviewed(false);
    try {
      const checked = reviewedStudioChecklist(preview, title, items);
      const saved = await saveStudioMarkdown("checklist", checked.text);
      setNotice(saved ? "Reviewed checklist saved as a new local file." : "Checklist export cancelled.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
    finally { setSaving(false); }
  }
  function restore(next: { title: string; items: ChecklistItem[] }) {
    if (disabled) return false;
    const hasEdits = title !== "Local checklist" || items.length !== 1 || !!items[0].text || items[0].done;
    if (hasEdits && !window.confirm("Replace the current checklist controls? The current controls will be lost unless you have staged or downloaded them.")) return false;
    setTitle(next.title); setItems(next.items); setPreview(undefined); setExportReviewed(false); setNotice("");
    return true;
  }
  return <section className="studio-matrix" aria-label="Interactive local checklist">
    <p className="eyebrow">Interactive local artefact</p><h3>Checklist</h3>
    <p>Track items in this view, then review a Markdown snapshot. Stage it in Studio or save a new local file to restore the controls later.</p>
    <label>Checklist title<input maxLength={100} value={title} disabled={disabled} onChange={(event) => { setTitle(event.target.value); setPreview(undefined); setExportReviewed(false); setNotice(""); }} /></label>
    <p role="status">{completed} of {items.length} items marked complete</p>
    {items.map((item, index) => <fieldset key={index} disabled={disabled}>
      <legend>Item {index + 1}</legend>
      <label className="checkbox-row"><input type="checkbox" checked={item.done} onChange={(event) => change(items.map((entry, position) => position === index ? { ...entry, done: event.target.checked } : entry))} /> Complete</label>
      <label>Item text<input maxLength={300} value={item.text} onChange={(event) => change(items.map((entry, position) => position === index ? { ...entry, text: event.target.value } : entry))} /></label>
      {items.length > 1 && <button type="button" onClick={() => change(items.filter((_, position) => position !== index))}>Remove item {index + 1}</button>}
    </fieldset>)}
    <button type="button" disabled={disabled || items.length >= 30} onClick={() => change([...items, { text: "", done: false }])}>Add checklist item</button>
    <button type="button" disabled={disabled} onClick={review}>Preview checklist Markdown</button>
    {preview && <><label>Exact checklist draft<textarea className="document-preview" readOnly rows={10} value={preview.text} /></label>
      <button type="button" disabled={disabled} onClick={stage}>Stage reviewed checklist in Studio</button>
      <label className="checkbox-row"><input type="checkbox" checked={exportReviewed} disabled={disabled || saving} onChange={(event) => setExportReviewed(event.target.checked)} /> I reviewed the checklist and its private details.</label>
      <button type="button" disabled={disabled || saving || !exportReviewed} onClick={() => void download()}>Save reviewed checklist</button></>}
    <p role="status">{notice}</p>
    <StudioChecklistCarry controls={{ title, items }} disabled={disabled} onApply={(next) => { change(next.items); setNotice("Selected checklist progress applied locally."); }} />
    <StudioChecklistChanges controls={{ title, items }} disabled={disabled} onStage={onStage} />
    <StudioChecklistImport disabled={disabled} onReplace={restore} />
    <StudioChecklistBrain connected={connected} disabled={disabled} onReplace={restore} />
  </section>;
}
