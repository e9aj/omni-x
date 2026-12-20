import { useState } from "react";
import type { MigrationExcerptSource } from "./migration-excerpt";
import { previewRedactedMigrationDraft, reviewedRedactedMigrationDraft, type RedactedMigrationDraft } from "./migration-redacted-draft";
import { migrationFullReviewPage, migrationFullReviewPagesShown } from "./migration-full-review";

export default function MigrationRedactedDraftView({ source, disabled, onStage, onImport }: {
  source: MigrationExcerptSource; disabled: boolean; onStage: (note: string, title: string) => boolean;
  onImport: (preview: RedactedMigrationDraft, destination: string) => Promise<void>;
}) {
  const [input, setInput] = useState("");
  const [preview, setPreview] = useState<RedactedMigrationDraft>();
  const [reviewed, setReviewed] = useState(false);
  const [notice, setNotice] = useState("");
  const [page, setPage] = useState(0);
  const [highestPage, setHighestPage] = useState(0);
  const [destination, setDestination] = useState("");
  const [confirming, setConfirming] = useState(false);
  const shown = preview ? migrationFullReviewPage(preview.note, page) : null;
  const allShown = !!preview && migrationFullReviewPagesShown(preview.note, highestPage);
  const phrases = () => input.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  function prepare() {
    if (disabled) return;
    try {
      setPreview(previewRedactedMigrationDraft(source, phrases())); setReviewed(false); setPage(0); setHighestPage(0); setConfirming(false);
      setNotice("Inspect the complete proposed draft for remaining private details.");
    } catch (error) { setPreview(undefined); setReviewed(false); setNotice(String(error)); }
  }
  function stage() {
    if (!preview || !reviewed || !allShown || disabled) return;
    try {
      const checked = reviewedRedactedMigrationDraft(preview, source, phrases());
      if (!onStage(checked.note, checked.title)) { setNotice("Studio draft was not replaced. The preview remains available."); return; }
      setPreview(undefined); setReviewed(false); setInput(""); setConfirming(false);
    } catch (error) { setPreview(undefined); setReviewed(false); setNotice(String(error)); }
  }
  function importNote() {
    if (!preview || !reviewed || !allShown || disabled || !destination.trim()) return;
    try {
      const checked = reviewedRedactedMigrationDraft(preview, source, phrases());
      if (!confirming) { setConfirming(true); return; }
      setConfirming(false); void onImport(checked, destination.trim());
    } catch (error) { setPreview(undefined); setReviewed(false); setConfirming(false); setNotice(String(error)); }
  }
  return <details className="candidate">
    <summary>Prepare a redacted full-conversation draft</summary>
    <p className="muted">Replace exact, case-sensitive phrases in visible message text. The original title and source path are omitted. Review the full result before opening Studio or creating a new Brain note. No provider is called.</p>
    <fieldset disabled={disabled}>
      <legend>Local redaction</legend>
      <label>Exact phrases, one per line<textarea className="document-preview" rows={4} maxLength={20_000} autoComplete="off" spellCheck={false}
        value={input} onChange={(event) => { setInput(event.target.value); setPreview(undefined); setReviewed(false); setConfirming(false); setNotice(""); }} /></label>
      <button type="button" disabled={!input.trim()} onClick={prepare}>Preview redacted draft</button>
      {preview && shown && <>
        <p>{preview.matches.reduce((sum, count) => sum + count, 0)} exact replacement(s) across {preview.matches.length} phrase(s).</p>
        <label>Exact proposed redacted note<textarea className="document-preview" readOnly rows={12} value={shown.text} /></label>
        {shown.pages > 1 && <div><button type="button" disabled={!page} onClick={() => setPage(page - 1)}>Previous redacted page</button>
          <span> Page {page + 1} of {shown.pages} </span><button type="button" disabled={page + 1 >= shown.pages} onClick={() => { setPage(page + 1); setHighestPage((prior) => Math.max(prior, page + 1)); }}>Next redacted page</button></div>}
        {!allShown && <p className="muted">Display every page before confirming the review.</p>}
        <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={!allShown} onChange={(event) => { setReviewed(event.target.checked); setConfirming(false); }} /> I reviewed the complete proposed draft for private details.</label>
        <button type="button" disabled={!reviewed || !allShown} onClick={stage}>Open reviewed redacted draft in Studio</button>
        <label>New Brain note path<input maxLength={400} value={destination} onChange={(event) => { setDestination(event.target.value); setConfirming(false); }} placeholder="Imports/redacted.md" /></label>
        {confirming && <p role="status">Create this exact redacted note at {destination.trim()}? Existing notes will be preserved.</p>}
        <button type="button" disabled={!reviewed || !allShown || !destination.trim()} onClick={importNote}>{confirming ? "Confirm redacted import" : "Review redacted import"}</button>
        {confirming && <button type="button" onClick={() => setConfirming(false)}>Cancel redacted import</button>}
        <button type="button" onClick={() => { setPreview(undefined); setReviewed(false); setConfirming(false); setNotice("Preview discarded."); }}>Discard redacted preview</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
