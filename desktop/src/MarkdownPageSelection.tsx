import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { addViewedMarkdownPage, parseMarkdownPages } from "./markdown-page-list";

export type SelectedMarkdown = {
  sourcePath: string; source_sha256: string; note_sha256: string; note_bytes: number;
  characters: number; first_page: number; last_page: number; pages?: number[];
};

type Preview = Omit<SelectedMarkdown, "sourcePath"> & { content: string };

export function MarkdownPageSelection({ path, sourceSha256, characters, viewedPage, mode, onMode, onSelect, disabled }: {
  path: string; sourceSha256: string; characters: number; viewedPage: number; mode: boolean;
  onMode: (mode: boolean) => void; onSelect: (selection: SelectedMarkdown | undefined) => void; disabled: boolean;
}) {
  const [first, setFirst] = useState("1");
  const [last, setLast] = useState("1");
  const [individual, setIndividual] = useState(false);
  const [pageList, setPageList] = useState("1");
  const [preview, setPreview] = useState<Preview>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef(0);
  const pageCount = Math.ceil(characters / 8_000);
  const a = Number(first), b = Number(last);
  const chosen = individual ? parseMarkdownPages(pageList, pageCount) :
    Number.isSafeInteger(a) && Number.isSafeInteger(b) && a >= 1 && b >= a && b <= pageCount && b - a < 10
      ? Array.from({ length: b - a + 1 }, (_, index) => a + index) : undefined;
  const addedPageList = addViewedMarkdownPage(pageList, viewedPage, pageCount);
  function clear() { ++request.current; setPreview(undefined); setNotice(""); setBusy(false); onSelect(undefined); }
  async function inspect() {
    if (!chosen || disabled || busy) return;
    const current = ++request.current;
    const firstPage = chosen[0], lastPage = chosen[chosen.length - 1];
    const pages = individual ? chosen : undefined;
    setBusy(true); setNotice(""); setPreview(undefined); onSelect(undefined);
    try {
      const result = await invoke<Preview>("backend_brain_inspect_markdown_selection", {
        path, sourceSha256, firstPage, lastPage, pages,
      });
      const expected = chosen.reduce((sum, page) => sum + Math.min(8_000, characters - (page - 1) * 8_000), 0);
      if (!result || result.source_sha256 !== sourceSha256 || result.first_page !== firstPage || result.last_page !== lastPage ||
          JSON.stringify(result.pages) !== JSON.stringify(pages) ||
          result.characters !== expected || !/^[a-f0-9]{64}$/.test(result.note_sha256) ||
          typeof result.content !== "string" || new TextEncoder().encode(result.content).length !== result.note_bytes ||
          result.note_bytes < 1 || result.note_bytes > 500_000 || !globalThis.crypto?.subtle) throw new Error("invalid");
      const hash = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(result.content));
      const actual = Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
      if (actual !== result.note_sha256) throw new Error("invalid");
      if (request.current !== current) return;
      setPreview(result); setNotice("Exact selected note preview verified locally.");
    } catch {
      if (request.current === current) setNotice("Could not verify the selected pages. Inspect the source again.");
    } finally { if (request.current === current) setBusy(false); }
  }
  return <section className="candidate" aria-label="Select Markdown pages">
    <h4>Choose import scope</h4>
    <label className="checkbox-row"><input type="checkbox" checked={mode} disabled={disabled} onChange={(event) => { clear(); onMode(event.target.checked); }} /> Import selected pages only</label>
    {mode && <>
      <p>Pages contain 8,000 source characters each. Select up to ten of {pageCount}.</p>
      <label className="checkbox-row"><input type="checkbox" checked={individual} disabled={disabled || busy} onChange={(event) => { clear(); setIndividual(event.target.checked); }} /> Choose individual pages</label>
      {individual ? <>
        <label>Page numbers in ascending order<input value={pageList} maxLength={100} placeholder="1, 3, 7" disabled={disabled || busy} onChange={(event) => { clear(); setPageList(event.target.value); }} /></label>
        <button type="button" disabled={disabled || busy || addedPageList === undefined} onClick={() => {
          if (addedPageList === undefined) return;
          clear(); setPageList(addedPageList); setNotice(`Page ${viewedPage} added to the selection. Preview the selected pages again before importing.`);
        }}>Add currently viewed page {viewedPage}</button>
        <p className="muted">Navigate the source preview above to add another page. Pages already selected cannot be added twice. Edit the list to remove a page.</p>
      </> : <>
        <label>First page<input type="number" min={1} max={pageCount} value={first} disabled={disabled || busy} onChange={(event) => { clear(); setFirst(event.target.value); }} /></label>
        <label>Last page<input type="number" min={1} max={pageCount} value={last} disabled={disabled || busy} onChange={(event) => { clear(); setLast(event.target.value); }} /></label>
      </>}
      {individual && !chosen && <p role="alert">Enter up to ten unique page numbers in ascending order, separated by commas.</p>}
      <button type="button" disabled={disabled || busy || !chosen} onClick={() => void inspect()}>{busy ? "Inspecting…" : "Preview selected pages"}</button>
      {preview && <><label>Exact selected Brain note, including provenance<textarea className="document-preview" readOnly value={preview.content} /></label>
        <button type="button" disabled={disabled} onClick={() => {
          const { content: _content, ...selection } = preview;
          onSelect({ ...selection, sourcePath: path });
          setNotice("Selected pages are ready for the existing import confirmation.");
        }}>Use these selected pages</button></>}
      <p role="status">{notice}</p>
    </>}
  </section>;
}
