import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { MigrationExcerptSource } from "./migration-excerpt";
import { checkedMigrationSourcePage, compareMigrationSources, validMigrationExportPath, type SourcePage } from "./migration-source-comparison";
import MigrationDifferenceReview from "./MigrationDifferenceReview";

export default function MigrationSourceComparison({ path, source, disabled }: {
  path: string; source: MigrationExcerptSource; disabled: boolean;
}) {
  const [otherPath, setOtherPath] = useState("");
  const [page, setPage] = useState<SourcePage>();
  const [selected, setSelected] = useState("");
  const [result, setResult] = useState<{ first: string; second: string }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ path, source, otherPath, disabled });
  live.current = { path, source, otherPath, disabled };
  useEffect(() => {
    generation.current++; setOtherPath(""); setPage(undefined); setSelected(""); setResult(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [path, source.conversation_id, source.source_sha256, source.content]);

  function current(ticket: number, chosenPath: string) {
    const state = live.current;
    return ticket === generation.current && !state.disabled && state.path === path && state.otherPath.trim() === chosenPath &&
      state.source.conversation_id === source.conversation_id && state.source.source_sha256 === source.source_sha256 && state.source.content === source.content;
  }
  async function browse(offset: number) {
    const chosenPath = otherPath.trim();
    if (disabled || busy || !validMigrationExportPath(chosenPath) || !validMigrationExportPath(path)) return;
    const ticket = ++generation.current;
    const expected = page?.source;
    setBusy(true); setResult(undefined); setSelected(""); setNotice("Inspecting the selected local export…");
    try {
      const raw = await invoke<unknown>("backend_brain_import_conversations", { path: chosenPath, offset });
      const checked = checkedMigrationSourcePage(raw, offset, expected);
      if (current(ticket, chosenPath)) { setPage(checked); setNotice("Select the matching conversation explicitly. No matching was inferred."); }
    } catch {
      if (current(ticket, chosenPath)) { setPage(undefined); setNotice("The export could not be verified. Inspect it again from the first page."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  async function compare() {
    const chosenPath = otherPath.trim();
    if (disabled || busy || !page || !selected || !page.items.some(item => item.id === selected)) return;
    const ticket = ++generation.current;
    setBusy(true); setResult(undefined); setNotice("Rechecking both selected local conversations…");
    try {
      const checked = await compareMigrationSources({ path, source }, { path: chosenPath, id: selected, source: page.source },
        (path, conversationId, sourceSha256) => invoke("backend_brain_inspect_conversation", { path, conversationId, sourceSha256 }),
        () => current(ticket, chosenPath));
      if (current(ticket, chosenPath)) { setResult(checked); setNotice("Read-only comparison ready. No note was created or modified."); }
    } catch {
      if (current(ticket, chosenPath)) setNotice("One of the selected exports changed or could not be verified. Inspect both again.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Compare with another local export</summary>
    <p className="muted">Choose a second workspace-relative JSON or ZIP export and select its conversation explicitly. Comparison covers the bounded visible note text, including provenance. Longer conversations may be truncated. No source text is saved or sent to a provider.</p>
    <fieldset disabled={disabled || busy}><legend>Local export comparison</legend>
      <label>Second export path<input maxLength={400} value={otherPath} placeholder="exports/earlier.json" onChange={event => {
        setOtherPath(event.target.value); setPage(undefined); setSelected(""); setResult(undefined); setNotice("");
      }} /></label>
      <button type="button" disabled={!validMigrationExportPath(otherPath.trim()) || !validMigrationExportPath(path)} onClick={() => void browse(0)}>Inspect second export</button>
      {page && <>
        <p>Second export fingerprint · {page.source}</p>
        <label>Conversation from second export<select value={selected} onChange={event => { setSelected(event.target.value); setResult(undefined); setNotice(""); }}>
          <option value="">Choose a conversation</option>{page.items.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        <button type="button" disabled={!page.offset} onClick={() => void browse(page.offset - 200)}>Previous export page</button>
        <span> Page {page.offset / 200 + 1} </span>
        <button type="button" disabled={page.next === null} onClick={() => page.next !== null && void browse(page.next)}>Next export page</button>
        <button type="button" disabled={!selected} onClick={() => void compare()}>Compare selected conversations</button>
      </>}
      {result && <>
        <p>Source paths and fingerprints may differ even when the visible conversation text is identical.</p>
        <MigrationDifferenceReview key={JSON.stringify([source.source_sha256, page?.source, selected])} original={result.first} existing={result.second} />
        <label>First bounded note<textarea className="document-preview" readOnly value={result.first} /></label>
        <label>Second bounded note<textarea className="document-preview" readOnly value={result.second} /></label>
        <button type="button" onClick={() => setResult(undefined)}>Clear comparison text</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
