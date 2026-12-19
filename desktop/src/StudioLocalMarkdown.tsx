import { useRef, useState } from "react";
import { readStudioMarkdown, studioMarkdownFilename, studioMarkdownSnapshot, type LocalStudioMarkdown } from "./studio-local-markdown";

export function StudioLocalMarkdown({ title, content, disabled, onStage }: {
  title: string; content: string; disabled: boolean; onStage: (content: string, title: string) => boolean;
}) {
  const generation = useRef(0);
  const [imported, setImported] = useState<LocalStudioMarkdown>();
  const [exported, setExported] = useState<LocalStudioMarkdown>();
  const [importReviewed, setImportReviewed] = useState(false);
  const [exportReviewed, setExportReviewed] = useState(false);
  const [notice, setNotice] = useState("");
  const exportCurrent = !!exported && exported.title === title.trim() && exported.content === content;
  async function select(file?: File) {
    const ticket = ++generation.current;
    setImported(undefined); setImportReviewed(false); setNotice("");
    if (!file || disabled) return;
    try {
      const draft = await readStudioMarkdown(file);
      if (ticket === generation.current) { setImported(draft); setNotice("Review the selected local Markdown before staging it."); }
    } catch (error) { if (ticket === generation.current) setNotice(String(error)); }
  }
  function stage() {
    if (!imported || !importReviewed || disabled) return;
    if (onStage(imported.content, imported.title)) {
      setImported(undefined); setImportReviewed(false); setNotice("Local Markdown staged as an unsaved Studio draft.");
    }
  }
  function prepare() {
    try { setExported(studioMarkdownSnapshot(title, content)); setExportReviewed(false); setNotice("Review the exact draft body and filename before downloading."); }
    catch (error) { setExported(undefined); setNotice(String(error)); }
  }
  function download() {
    if (!exported || !exportCurrent || !exportReviewed || disabled) return;
    const url = URL.createObjectURL(new Blob([exported.content], { type: "text/markdown;charset=utf-8" }));
    try {
      const link = document.createElement("a"); link.href = url; link.download = studioMarkdownFilename(exported.title); link.click();
    } finally { URL.revokeObjectURL(url); }
    setExportReviewed(false); setNotice("Download requested for the reviewed Markdown body.");
  }
  return <section className="candidate" aria-label="Local Studio Markdown files">
    <h3>Local Markdown files</h3>
    <p className="muted">Import or export the editable draft body on this device. No provider is contacted and no Brain note is created.</p>
    <label>Import Markdown<input type="file" accept=".md,text/markdown" disabled={disabled} onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; void select(file); }} /></label>
    {imported && <><label>Imported title<input value={imported.title} maxLength={100} disabled={disabled} onChange={(event) => { setImported({ ...imported, title: event.target.value }); setImportReviewed(false); }} /></label>
      <label>Exact imported body<textarea className="document-preview" readOnly rows={8} value={imported.content} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={importReviewed} disabled={disabled} onChange={(event) => setImportReviewed(event.target.checked)} /> I reviewed the imported draft.</label>
      <button type="button" disabled={disabled || !importReviewed || !imported.title.trim()} onClick={stage}>Stage imported draft</button>
      <button type="button" disabled={disabled} onClick={() => { generation.current++; setImported(undefined); setImportReviewed(false); setNotice("Import discarded."); }}>Discard import</button></>}
    <button type="button" disabled={disabled || !content.trim()} onClick={prepare}>Prepare draft export</button>
    {exportCurrent && exported && <><label>Exact export body<textarea className="document-preview" readOnly rows={8} value={exported.content} /></label>
      <p>Filename {studioMarkdownFilename(exported.title)}</p>
      <label className="checkbox-row"><input type="checkbox" checked={exportReviewed} disabled={disabled} onChange={(event) => setExportReviewed(event.target.checked)} /> I reviewed the export and its private details.</label>
      <button type="button" disabled={disabled || !exportReviewed} onClick={download}>Download reviewed draft body</button></>}
    {exported && !exportCurrent && <p role="status">The draft changed. Prepare a new export.</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
