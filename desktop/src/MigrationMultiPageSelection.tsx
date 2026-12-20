import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { checkedMessageWindow, type MessagePassage, type MigrationMessageWindow } from "./migration-message-window";
import { previewMultiWindowDraft, recheckMultiWindowDraft, type MultiWindowDraft } from "./migration-multi-window";
import { migrationFullReviewPage, migrationFullReviewPagesShown } from "./migration-full-review";
import MigrationPassagePlanTransfer from "./MigrationPassagePlanTransfer";

type Selection = { window: MigrationMessageWindow; passages: MessagePassage[] };

export default function MigrationMultiPageSelection({ path, id, sha, disabled, onStage, onImport }: {
  path: string; id: string; sha: string; disabled: boolean; onStage: (note: string, title: string) => boolean;
  onImport: (draft: MultiWindowDraft, destination: string) => Promise<void>;
}) {
  const [page, setPage] = useState<MigrationMessageWindow>();
  const [selections, setSelections] = useState<Selection[]>([]);
  const [draft, setDraft] = useState<MultiWindowDraft>();
  const [reviewed, setReviewed] = useState(false);
  const [reviewPage, setReviewPage] = useState(0);
  const [highestPage, setHighestPage] = useState(0);
  const [destination, setDestination] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const request = useRef(0);
  const context = JSON.stringify([path, id, sha]);
  const live = useRef({ context, disabled });
  live.current = { context, disabled };
  useEffect(() => {
    request.current++; setPage(undefined); setSelections([]); setDraft(undefined);
    setReviewed(false); setReviewPage(0); setHighestPage(0); setDestination(""); setConfirming(false); setBusy(false); setNotice("");
    return () => { request.current++; };
  }, [context]);
  async function read(offset: number) {
    const result = await invoke<unknown>("backend_brain_inspect_message_window", {
      path, conversationId: id, sourceSha256: sha, offset,
    });
    return checkedMessageWindow(result, id, sha, offset);
  }
  async function navigate(offset: number) {
    if (disabled || busy) return;
    const ticket = ++request.current;
    const current = () => ticket === request.current && live.current.context === context && !live.current.disabled;
    setBusy(true); setNotice(""); setDraft(undefined); setReviewed(false);
    try {
      const result = await read(offset);
      if (current()) {
        const previous = selections.find((item) => item.window.offset === offset);
        if (previous && JSON.stringify(previous.window) !== JSON.stringify(result)) {
          setPage(undefined); setSelections([]);
          setNotice("The selected page changed. Selections were cleared; inspect the export again.");
        } else setPage(result);
      }
    } catch {
      if (current()) { setPage(undefined); setSelections([]); setNotice("The local export could not be verified. Selections were cleared."); }
    } finally { if (ticket === request.current) setBusy(false); }
  }
  function update(index: number, change: Partial<MessagePassage> | null) {
    if (!page || disabled || busy) return;
    const existing = selections.find((item) => item.window.offset === page.offset);
    if (!existing && change && selections.length >= 3) { setNotice("Select at most three pages. Remove a selection first."); return; }
    setSelections((items) => {
      const old = items.find((item) => item.window.offset === page.offset);
      const parts = old?.passages ?? [];
      const next = !change ? parts.filter((part) => part.index !== index)
        : parts.some((part) => part.index === index)
          ? parts.map((part) => part.index === index ? { ...part, ...change } : part)
          : [...parts, { index, start: 0, end: 0, ...change }];
      const rest = items.filter((item) => item.window.offset !== page.offset);
      return next.length ? [...rest, { window: page, passages: next }] : rest;
    });
    setDraft(undefined); setReviewed(false); setNotice("");
  }
  useEffect(() => { setReviewPage(0); setHighestPage(0); setConfirming(false); }, [draft]);
  function preview() {
    try {
      setDraft(previewMultiWindowDraft(selections)); setReviewed(false);
      setNotice("Review the complete proposed text before opening Studio or creating a Brain note.");
    } catch (error) { setDraft(undefined); setReviewed(false); setNotice(error instanceof Error ? error.message : "Selection could not be reviewed."); }
  }
  async function stage() {
    if (!draft || !reviewed || disabled || busy) return;
    const ticket = ++request.current;
    const current = () => ticket === request.current && live.current.context === context && !live.current.disabled;
    setBusy(true); setNotice("Rechecking all selected pages in the local export…");
    try {
      const checked = await recheckMultiWindowDraft(draft, read, current);
      if (!current()) return;
      if (onStage(checked.note, checked.title)) {
        setPage(undefined); setSelections([]); setDraft(undefined); setReviewed(false);
        setNotice("Opened the reviewed text as an unsaved Studio draft.");
      } else setNotice("The existing Studio draft was preserved.");
    } catch {
      if (current()) {
        setPage(undefined); setSelections([]); setDraft(undefined); setReviewed(false);
        setNotice("A selected page or the export changed. Selections were cleared; inspect it again.");
      }
    } finally { if (ticket === request.current) setBusy(false); }
  }
  async function importDraft() {
    const allShown = draft && migrationFullReviewPagesShown(draft.note, highestPage);
    if (!draft || !reviewed || !allShown || disabled || busy || !destination.trim()) return;
    if (!confirming) { setConfirming(true); return; }
    const ticket = ++request.current;
    const current = () => ticket === request.current && live.current.context === context && !live.current.disabled;
    setBusy(true); setNotice("Rechecking every selected page in the local export…");
    try {
      const checked = await recheckMultiWindowDraft(draft, read, current);
      if (!current()) return;
      setConfirming(false);
      await onImport(checked, destination.trim());
    } catch {
      if (current()) {
        setPage(undefined); setSelections([]); setDraft(undefined); setReviewed(false); setConfirming(false);
        setNotice("A selected page or the export changed. Selections were cleared; inspect it again.");
      }
    } finally { if (ticket === request.current) setBusy(false); }
  }
  const shown = draft ? migrationFullReviewPage(draft.note, reviewPage) : undefined;
  const allShown = !!draft && migrationFullReviewPagesShown(draft.note, highestPage);
  return <details className="candidate">
    <summary>Combine visible passages across pages</summary>
    <p className="muted">Select passages from up to three local message pages, totalling at most 8,000 characters. Only selected visible text can enter an unsaved Studio draft or a new Brain note. No provider is called.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Cross-page selection</legend>
      {!page && <button type="button" onClick={() => void navigate(0)}>Load first message page</button>}
      {page && <>
        <p>Messages {page.offset + 1}–{page.offset + page.messages.length} of {page.total}</p>
        <button type="button" disabled={!page.offset} onClick={() => void navigate(page.offset - 4)}>Previous page</button>
        <button type="button" disabled={page.next_offset === null} onClick={() => page.next_offset !== null && void navigate(page.next_offset)}>Next page</button>
        {page.messages.map((message, index) => {
          const part = selections.find((item) => item.window.offset === page.offset)?.passages.find((item) => item.index === index);
          const number = page.offset + index + 1;
          return <div className="candidate" key={number}>
            <label className="checkbox-row"><input type="checkbox" checked={!!part} onChange={(event) => {
              let end = Math.min(message.text.length, 8000);
              if (/[\uD800-\uDBFF]$/.test(message.text.slice(0, end))) end--;
              update(index, event.target.checked ? { start: 0, end } : null);
            }} /> Select message {number} · {message.role}</label>
            {part && <>
              <label>Visible message {number}<textarea className="document-preview" readOnly value={message.text} onSelect={(event) => {
                const { selectionStart: start, selectionEnd: end } = event.currentTarget;
                if (end > start && (start !== part.start || end !== part.end)) update(index, { start, end });
              }} /></label>
              <label>Start position<input type="number" min={0} max={message.text.length} value={part.start} onChange={(event) => update(index, { start: Number(event.target.value) })} /></label>
              <label>End position (exclusive)<input type="number" min={0} max={message.text.length} value={part.end} onChange={(event) => update(index, { end: Number(event.target.value) })} /></label>
            </>}
          </div>;
        })}
      </>}
      {selections.length > 0 && <ul>{[...selections].sort((a, b) => a.window.offset - b.window.offset).map((item) => <li key={item.window.offset}>
        Page {item.window.offset / 4 + 1} · {item.passages.length} selected message(s)
        <button type="button" onClick={() => {
          setSelections((items) => items.filter((entry) => entry.window.offset !== item.window.offset));
          setDraft(undefined); setReviewed(false); setNotice("");
        }}>Remove page selection</button>
      </li>)}</ul>}
      <button type="button" disabled={selections.length < 2} onClick={preview}>Preview combined passages</button>
      {draft && <>
        {shown && <>
          <p>Exact proposed note · page {shown.page + 1} of {shown.pages}</p>
          <label>Proposed note text<textarea className="document-preview" readOnly rows={12} value={shown.text} /></label>
          <button type="button" disabled={!shown.page} onClick={() => setReviewPage(shown.page - 1)}>Previous review page</button>
          <button type="button" disabled={shown.page + 1 >= shown.pages} onClick={() => {
            const next = shown.page + 1; setReviewPage(next); setHighestPage(Math.max(highestPage, next));
          }}>Next review page</button>
        </>}
        <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={!allShown} onChange={(event) => {
          setReviewed(event.target.checked); setConfirming(false);
        }} /> I reviewed the complete proposed note.</label>
        <button type="button" disabled={!reviewed || !allShown} onClick={() => void stage()}>Open reviewed combined draft in Studio</button>
        <label>New Brain note path<input value={destination} maxLength={400} placeholder="Imports/combined-passages.md"
          onChange={(event) => { setDestination(event.target.value); setConfirming(false); }} /></label>
        {confirming && <p role="status">Create this exact reviewed note at {destination.trim()}? Existing notes will be preserved.</p>}
        <button type="button" disabled={!reviewed || !allShown || !destination.trim()} onClick={() => void importDraft()}>
          {confirming ? "Confirm combined passage import" : "Review combined passage import"}</button>
        {confirming && <button type="button" onClick={() => setConfirming(false)}>Cancel import</button>}
        <button type="button" onClick={() => { setDraft(undefined); setReviewed(false); }}>Discard preview</button>
      </>}
      <MigrationPassagePlanTransfer multiPageOnly path={path} id={id} sha={sha} draft={draft} reviewed={reviewed}
        disabled={disabled || busy} readPage={read} onRestore={(result) => {
          setPage(undefined); setSelections(result.pages.map(page => ({ window: page.window, passages: page.passages })));
          setDraft(result); setReviewed(false); setNotice("");
        }} />
      <button type="button" onClick={() => { setPage(undefined); setSelections([]); setDraft(undefined); setReviewed(false); setNotice("Local selection cleared."); }}>Clear all selections</button>
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
