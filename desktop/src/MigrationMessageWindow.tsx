import { useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { checkedMessageWindow, previewWindowDraft, recheckWindowDraft, type MessagePassage, type MigrationMessageWindow, type WindowDraft } from "./migration-message-window";
import { migrationFullReviewPage, migrationFullReviewPagesShown } from "./migration-full-review";
import type { MigrationExcerptSource } from "./migration-excerpt";
import MigrationWindowSearch from "./MigrationWindowSearch";
import MigrationMultiPageSelection from "./MigrationMultiPageSelection";
import type { MultiWindowDraft } from "./migration-multi-window";
import MigrationLongMessageReview from "./MigrationLongMessageReview";
import MigrationPassagePlanTransfer from "./MigrationPassagePlanTransfer";
import type { LongMessageDraft } from "./migration-long-message";

export default function MigrationMessageWindow({ path, source, disabled, onStage, onImport, onImportMulti, onImportFragment }: {
  path: string; source: MigrationExcerptSource; disabled: boolean; onStage: (note: string, title: string) => boolean;
  onImport: (draft: WindowDraft, destination: string) => Promise<void>;
  onImportMulti: (draft: MultiWindowDraft, destination: string) => Promise<void>;
  onImportFragment: (draft: LongMessageDraft, destination: string) => Promise<void>;
}) {
  const [windowPage, setWindowPage] = useState<MigrationMessageWindow | null>(null);
  const [passages, setPassages] = useState<MessagePassage[]>([]);
  const [draft, setDraft] = useState<WindowDraft | null>(null);
  const transferable = useMemo<MultiWindowDraft | undefined>(() => draft ?
    { note: draft.note, title: draft.title, pages: [draft] } : undefined, [draft]);
  const [reviewed, setReviewed] = useState(false);
  const [reviewPage, setReviewPage] = useState(0);
  const [highestPage, setHighestPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [destination, setDestination] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [metadataIssue, setMetadataIssue] = useState(false);
  const request = useRef(0);
  const live = useRef({ path, id: source.conversation_id, sha: source.source_sha256, disabled });
  live.current = { path, id: source.conversation_id, sha: source.source_sha256, disabled };
  const key = JSON.stringify([path, source.conversation_id, source.source_sha256]);
  const liveKey = () => JSON.stringify([live.current.path, live.current.id, live.current.sha]);
  useEffect(() => {
    request.current++;
    setWindowPage(null); setPassages([]); setDraft(null); setReviewed(false);
    setReviewPage(0); setHighestPage(0); setBusy(false); setNotice(""); setDestination(""); setConfirming(false); setMetadataIssue(false);
    return () => { request.current++; };
  }, [key]);
  function clearDraft() {
    setDraft(null); setReviewed(false); setReviewPage(0); setHighestPage(0); setNotice(""); setConfirming(false);
  }
  async function readPage(offset: number) {
    const result = await invoke<unknown>("backend_brain_inspect_message_window", {
      path, conversationId: source.conversation_id, sourceSha256: source.source_sha256, offset,
    });
    return checkedMessageWindow(result, source.conversation_id, source.source_sha256, offset);
  }
  async function navigate(offset: number) {
    if (disabled || busy) return;
    const token = ++request.current;
    setBusy(true); setNotice("");
    try {
      const result = await readPage(offset);
      if (token !== request.current || key !== liveKey() || live.current.disabled) return;
      setWindowPage(result); setPassages([]); clearDraft();
    } catch {
      if (token === request.current && key === liveKey()) {
        setWindowPage(null); setPassages([]); clearDraft();
        setNotice("Visible messages are unavailable or the export changed. Inspect the export again.");
      }
    } finally { if (token === request.current) setBusy(false); }
  }
  function updatePassage(index: number, change: Partial<MessagePassage> | null) {
    setPassages((items) => {
      const existing = items.find((item) => item.index === index);
      if (!change) return items.filter((item) => item.index !== index);
      if (!existing) return [...items, { index, start: 0, end: 0, ...change }];
      return items.map((item) => item.index === index ? { ...item, ...change } : item);
    });
    clearDraft();
  }
  function prepare() {
    if (!windowPage) return;
    try {
      setDraft(previewWindowDraft(windowPage, passages)); setReviewed(false); setReviewPage(0); setHighestPage(0);
      setNotice("Review every page of the exact proposed draft.");
    } catch (error) { clearDraft(); setNotice(error instanceof Error ? error.message : "Draft unavailable."); }
  }
  async function stage() {
    if (!draft || !reviewed || !migrationFullReviewPagesShown(draft.note, highestPage) || disabled || busy) return;
    const token = ++request.current;
    setBusy(true); setNotice("Rechecking the local export…");
    try {
      const fresh = await readPage(draft.window.offset);
      if (token !== request.current || key !== liveKey() || live.current.disabled) return;
      const checked = recheckWindowDraft(draft, fresh);
      if (onStage(checked.note, checked.title)) {
        clearDraft(); setPassages([]); setNotice("Reviewed messages opened as an unsaved Studio draft.");
      } else setNotice("The existing Studio draft was preserved.");
    } catch {
      if (token === request.current && key === liveKey()) {
        clearDraft(); setWindowPage(null); setPassages([]);
        setNotice("The export or selection changed. Inspect the export again.");
      }
    } finally { if (token === request.current) setBusy(false); }
  }
  async function importDraft() {
    if (!draft || !reviewed || !migrationFullReviewPagesShown(draft.note, highestPage) || disabled || busy || !destination.trim()) return;
    if (!confirming) { setConfirming(true); return; }
    const token = ++request.current;
    setBusy(true); setNotice("Rechecking the local export…");
    try {
      const fresh = await readPage(draft.window.offset);
      if (token !== request.current || key !== liveKey() || live.current.disabled) return;
      const checked = recheckWindowDraft(draft, fresh);
      setConfirming(false);
      await onImport(checked, destination.trim());
    } catch {
      if (token === request.current && key === liveKey()) {
        clearDraft(); setWindowPage(null); setPassages([]);
        setNotice("The export or selection changed. Inspect the export again.");
      }
    } finally { if (token === request.current) setBusy(false); }
  }
  const shown = draft ? migrationFullReviewPage(draft.note, reviewPage) : null;
  const allShown = !!draft && migrationFullReviewPagesShown(draft.note, highestPage);
  return <details className="candidate">
    <summary>Browse all visible conversation messages</summary>
    <p className="muted">Review four messages at a time, including messages beyond the full-note import limit. Select passages totalling up to 8,000 characters. Changing pages clears selections. Only the reviewed passages enter an unsaved Studio draft.</p>
    <MigrationMultiPageSelection path={path} id={source.conversation_id} sha={source.source_sha256} disabled={disabled} onStage={onStage} onImport={onImportMulti} />
    <MigrationWindowSearch path={path} id={source.conversation_id} sha={source.source_sha256}
      disabled={disabled || busy} onOpen={(offset) => void navigate(offset)} />
    <fieldset disabled={disabled || busy}>
      <legend>Local message review</legend>
      <button type="button" onClick={() => { void (async () => {
        try {
          const { readWindowRecovery } = await import("./migration-window-recovery");
          readWindowRecovery(localStorage); setMetadataIssue(false); setNotice("Paged comparison metadata is readable.");
        } catch { setMetadataIssue(true); setNotice("Paged comparison metadata could not be read."); }
      })(); }}>Check paged recovery metadata</button>
      {metadataIssue && <button type="button" onClick={() => { void (async () => {
        if (!window.confirm("Discard only unreadable paged comparison metadata? Brain notes and ordinary recovery locks remain unchanged.")) return;
        try {
          const { discardUnreadableWindowRecovery } = await import("./migration-window-recovery");
          discardUnreadableWindowRecovery(localStorage); setMetadataIssue(false);
          setNotice("Unreadable comparison metadata removed. Brain notes and recovery locks are unchanged.");
        } catch { setNotice("Comparison metadata was preserved. Check local storage and try again."); }
      })(); }}>Discard unreadable comparison metadata</button>}
      {!windowPage && <button type="button" onClick={() => void navigate(0)}>Load visible messages</button>}
      {windowPage && <>
        <p>Messages {windowPage.offset + 1}–{windowPage.offset + windowPage.messages.length} of {windowPage.total}</p>
        <div><button type="button" disabled={!windowPage.offset} onClick={() => void navigate(windowPage.offset - 4)}>Previous messages</button>
          <button type="button" disabled={windowPage.next_offset === null} onClick={() => windowPage.next_offset !== null && void navigate(windowPage.next_offset)}>Next messages</button></div>
        {windowPage.messages.map((message, index) => {
          const passage = passages.find((item) => item.index === index);
          const number = windowPage.offset + index + 1;
          return <div key={number} className="candidate">
            <label className="checkbox-row"><input type="checkbox" checked={!!passage} onChange={(event) => {
              let end = Math.min(8_000, message.text.length);
              if (/[\uD800-\uDBFF]$/.test(message.text.slice(0, end))) end--;
              updatePassage(index, event.target.checked ? { start: 0, end } : null);
            }} /> Select message {number} · {message.role}</label>
            {message.truncated && <>
              <p className="muted">This preview is limited to the first 20,000 characters.</p>
              <MigrationLongMessageReview path={path} id={source.conversation_id} sha={source.source_sha256}
                index={windowPage.offset + index} role={message.role} disabled={disabled || busy} onStage={onStage} onImport={onImportFragment} />
            </>}
            <label>Message {number} text<textarea className="document-preview" readOnly rows={5} value={message.text}
              onSelect={(event) => {
                const { selectionStart: start, selectionEnd: end } = event.currentTarget;
                if (passage && end > start && (start !== passage.start || end !== passage.end)) updatePassage(index, { start, end });
              }} /></label>
            {passage && <div>
              <label>Start position for message {number}<input type="number" min={0} max={message.text.length} value={passage.start}
                onChange={(event) => updatePassage(index, { start: Number(event.target.value) })} /></label>
              <label>End position for message {number} (exclusive)<input type="number" min={0} max={message.text.length} value={passage.end}
                onChange={(event) => updatePassage(index, { end: Number(event.target.value) })} /></label>
              <p className="muted">Positions use UTF-16 units. Select text above to adjust the range.</p>
            </div>}
          </div>;
        })}
        <button type="button" disabled={!passages.length} onClick={prepare}>Preview selected passages</button>
      </>}
      {draft && shown && <>
        <label>Exact proposed Studio draft<textarea className="document-preview" readOnly rows={10} value={shown.text} /></label>
        {shown.pages > 1 && <div><button type="button" disabled={!reviewPage} onClick={() => setReviewPage(reviewPage - 1)}>Previous draft page</button>
          <span> Page {reviewPage + 1} of {shown.pages} </span>
          <button type="button" disabled={reviewPage + 1 >= shown.pages} onClick={() => {
            setReviewPage(reviewPage + 1); setHighestPage(Math.max(highestPage, reviewPage + 1));
          }}>Next draft page</button></div>}
        {!allShown && <p className="muted">Display every draft page before confirming.</p>}
        <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={!allShown} onChange={(event) => { setReviewed(event.target.checked); setConfirming(false); }} /> I reviewed the complete proposed draft.</label>
        <button type="button" disabled={!reviewed || !allShown} onClick={() => void stage()}>Open reviewed passages in Studio</button>
        <label>New Brain note path<input value={destination} maxLength={400} placeholder="Imports/selected-passages.md"
          onChange={(event) => { setDestination(event.target.value); setConfirming(false); }} /></label>
        {confirming && <p role="status">Create only this exact reviewed note at {destination.trim()}? Existing notes will be preserved.</p>}
        <button type="button" disabled={!reviewed || !allShown || !destination.trim()} onClick={() => void importDraft()}>{confirming ? "Confirm passage import" : "Review passage import"}</button>
        {confirming && <button type="button" onClick={() => setConfirming(false)}>Cancel passage import</button>}
        <button type="button" onClick={clearDraft}>Discard draft preview</button>
      </>}
      <MigrationPassagePlanTransfer singlePageOnly path={path} id={source.conversation_id} sha={source.source_sha256}
        draft={transferable} reviewed={reviewed} disabled={disabled || busy} readPage={readPage} onRestore={(result) => {
          const page = result.pages[0];
          if (result.pages.length !== 1) { setNotice("This plan spans multiple pages. Open it in cross-page selection."); return; }
          setWindowPage(page.window); setPassages(page.passages); setDraft(page); setReviewed(false);
          setReviewPage(0); setHighestPage(0); setConfirming(false); setNotice("Selection restored. Review the exact draft again.");
        }} />
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
