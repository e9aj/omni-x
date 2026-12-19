import { useState } from "react";
import { previewStudioChecklist, reviewedStudioChecklist, type ChecklistItem, type ChecklistPreview } from "./studio-checklist";

export function StudioChecklist({ disabled, onStage }: { disabled: boolean; onStage: (content: string, title: string) => void }) {
  const [title, setTitle] = useState("Local checklist");
  const [items, setItems] = useState<ChecklistItem[]>([{ text: "", done: false }]);
  const [preview, setPreview] = useState<ChecklistPreview>();
  const [notice, setNotice] = useState("");
  const completed = items.filter((item) => item.done).length;
  function change(next: ChecklistItem[]) { setItems(next); setPreview(undefined); setNotice(""); }
  function review() {
    try { setPreview(previewStudioChecklist(title, items)); setNotice("Review the exact Markdown before staging it in Studio."); }
    catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  function stage() {
    if (!preview || disabled) return;
    try {
      const checked = reviewedStudioChecklist(preview, title, items);
      onStage(checked.text, checked.title);
      setNotice("Checklist offered to the Studio editor as an unsaved draft.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  return <section className="studio-matrix" aria-label="Interactive local checklist">
    <p className="eyebrow">Interactive local artefact</p><h3>Checklist</h3>
    <p>Track items in this view, then review a Markdown snapshot. The checklist is kept in this view only until you stage and save it in Studio.</p>
    <label>Checklist title<input maxLength={100} value={title} disabled={disabled} onChange={(event) => { setTitle(event.target.value); setPreview(undefined); setNotice(""); }} /></label>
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
      <button type="button" disabled={disabled} onClick={stage}>Stage reviewed checklist in Studio</button></>}
    <p role="status">{notice}</p>
  </section>;
}
