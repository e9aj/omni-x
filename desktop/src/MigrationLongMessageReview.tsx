import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import MigrationLongPlanTransfer from "./MigrationLongPlanTransfer";
import { checkedLongMessageFragment, MESSAGE_FRAGMENT_SIZE, previewLongMessageDraft, recheckLongMessageDraft,
  type LongMessageDraft, type MigrationMessageFragment } from "./migration-long-message";

export default function MigrationLongMessageReview({ path, id, sha, index, role, disabled, onStage, onImport }: {
  path: string; id: string; sha: string; index: number; role: "user" | "assistant"; disabled: boolean;
  onStage: (note: string, title: string) => boolean;
  onImport: (draft: LongMessageDraft, destination: string) => Promise<void>;
}) {
  const [fragment, setFragment] = useState<MigrationMessageFragment>();
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(0);
  const [pageNumber, setPageNumber] = useState("1");
  const [draft, setDraft] = useState<LongMessageDraft>();
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [destination, setDestination] = useState("");
  const [confirming, setConfirming] = useState(false);
  const generation = useRef(0);
  const context = JSON.stringify([path, id, sha, index, role]);
  const latest = useRef({ context, disabled });
  latest.current = { context, disabled };
  useEffect(() => {
    generation.current++; setFragment(undefined); setDraft(undefined); setReviewed(false); setBusy(false); setNotice(""); setDestination(""); setConfirming(false);
    return () => { generation.current++; };
  }, [context]);

  async function read(offset: number) {
    const raw = await invoke<unknown>("backend_brain_inspect_message_fragment", {
      path, conversationId: id, sourceSha256: sha, index, offset,
    });
    const result = checkedLongMessageFragment(raw, id, sha, index, offset);
    if (result.role !== role) throw new Error("The visible message changed.");
    return result;
  }
  async function load(offset: number) {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.context === context && !latest.current.disabled;
    setBusy(true); setDraft(undefined); setReviewed(false); setNotice("");
    try {
      const result = await read(offset);
      if (current()) { setFragment(result); setStart(0); setEnd(0); setPageNumber(String(offset / MESSAGE_FRAGMENT_SIZE + 1)); }
    } catch {
      if (current()) { setFragment(undefined); setNotice("The long message could not be verified. Inspect the exact export again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function preview() {
    if (!fragment || disabled) return;
    try { setDraft(previewLongMessageDraft(fragment, start, end)); setReviewed(false); setNotice(""); }
    catch (error) { setDraft(undefined); setNotice(error instanceof Error ? error.message : "Select visible text."); }
  }
  async function stage() {
    if (!draft || !reviewed || disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.context === context && !latest.current.disabled;
    setBusy(true); setNotice("Rechecking the exact local message…");
    try {
      const fresh = await read(draft.fragment.offset);
      if (!current()) return;
      const checked = recheckLongMessageDraft(draft, fresh);
      if (onStage(checked.note, checked.title)) {
        setFragment(undefined); setDraft(undefined); setReviewed(false);
        setNotice("Reviewed text opened as an unsaved Studio draft.");
      } else setNotice("The existing Studio draft was preserved.");
    } catch {
      if (current()) { setFragment(undefined); setDraft(undefined); setReviewed(false); setNotice("The message changed or could not be verified. Inspect it again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function changeRange(from: number, to: number) {
    setStart(from); setEnd(to); setDraft(undefined); setReviewed(false); setConfirming(false); setNotice("");
  }
  async function importPassage() {
    if (!draft || !reviewed || disabled || busy || !destination.trim()) return;
    if (!confirming) { setConfirming(true); return; }
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.context === context && !latest.current.disabled;
    setBusy(true); setConfirming(false); setNotice("Rechecking the exact local message…");
    try {
      const checked = recheckLongMessageDraft(draft, await read(draft.fragment.offset));
      if (!current()) return;
      await onImport(checked, destination.trim());
      if (current()) { setDraft(undefined); setReviewed(false); setFragment(undefined); setNotice("Import request finished. Check the migration status for its outcome."); }
    } catch {
      if (current()) { setDraft(undefined); setReviewed(false); setNotice("The message could not be verified. Review it again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Read beyond the clipped message</summary>
    <p className="muted">Read this visible message in local pages of up to 8,000 Unicode characters. Hidden and tool content remains excluded. Select a passage of up to 8,000 UTF-16 units for an unsaved Studio draft. Nothing is sent or saved here.</p>
    <fieldset disabled={disabled || busy}><legend>Long visible message</legend>
      {!fragment && <button type="button" onClick={() => void load(0)}>Load first text page</button>}
      {fragment && <>
        <p>Character page {Math.floor(fragment.offset / MESSAGE_FRAGMENT_SIZE) + 1} of {Math.ceil(fragment.total / MESSAGE_FRAGMENT_SIZE)}</p>
        <button type="button" disabled={!fragment.offset} onClick={() => void load(fragment.offset - MESSAGE_FRAGMENT_SIZE)}>Previous text page</button>
        <button type="button" disabled={fragment.next_offset === null} onClick={() => fragment.next_offset !== null && void load(fragment.next_offset)}>Next text page</button>
        <label>Text page number<input type="number" min={1} max={Math.ceil(fragment.total / MESSAGE_FRAGMENT_SIZE)} step={1}
          value={pageNumber} onChange={event => setPageNumber(event.target.value)} /></label>
        <button type="button" disabled={!Number.isSafeInteger(Number(pageNumber)) || Number(pageNumber) < 1 ||
          Number(pageNumber) > Math.ceil(fragment.total / MESSAGE_FRAGMENT_SIZE)}
          onClick={() => void load((Number(pageNumber) - 1) * MESSAGE_FRAGMENT_SIZE)}>Go to text page</button>
        <label>Visible message page<textarea className="document-preview" readOnly value={fragment.text} onSelect={event => {
          const { selectionStart: from, selectionEnd: to } = event.currentTarget;
          if (to > from && (from !== start || to !== end)) changeRange(from, to);
        }} /></label>
        <label>Start position in page<input type="number" min={0} max={fragment.text.length} value={start} onChange={event => changeRange(Number(event.target.value), end)} /></label>
        <label>End position in page (exclusive)<input type="number" min={0} max={fragment.text.length} value={end} onChange={event => changeRange(start, Number(event.target.value))} /></label>
        <p className="muted">Selection positions use UTF-16 units in the displayed page.</p>
        <button type="button" onClick={preview}>Preview selected passage</button>
      </>}
      {draft && <>
        <label>Exact proposed Studio draft<textarea className="document-preview" readOnly value={draft.note} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={reviewed} onChange={event => { setReviewed(event.target.checked); setConfirming(false); }} /> I reviewed the complete proposed draft.</label>
        <button type="button" disabled={!reviewed} onClick={() => void stage()}>Open reviewed passage in Studio</button>
        <label>New Brain note path<input value={destination} maxLength={400} placeholder="Imports/long-passage.md" onChange={event => { setDestination(event.target.value); setConfirming(false); }} /></label>
        {confirming && <p role="status">Create this exact passage at {destination.trim()}? Existing notes will be preserved.</p>}
        <button type="button" disabled={!reviewed || !destination.trim()} onClick={() => void importPassage()}>{confirming ? "Confirm passage import" : "Review passage import"}</button>
        {confirming && <button type="button" onClick={() => setConfirming(false)}>Cancel passage import</button>}
        <button type="button" onClick={() => { setDraft(undefined); setReviewed(false); }}>Discard preview</button>
      </>}
      {fragment && <button type="button" onClick={() => { setFragment(undefined); setDraft(undefined); setReviewed(false); setNotice(""); }}>Clear local message review</button>}
      <MigrationLongPlanTransfer id={id} sha={sha} index={index} draft={draft} reviewed={reviewed} disabled={disabled || busy} read={read}
        restore={result => {
          setFragment(result.fragment); setStart(result.start); setEnd(result.end); setPageNumber(String(result.fragment.offset / MESSAGE_FRAGMENT_SIZE + 1));
          setDraft(result); setReviewed(false); setConfirming(false); setNotice("Passage restored. Review the exact draft again.");
        }} />
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
