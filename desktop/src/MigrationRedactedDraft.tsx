import { useState } from "react";
import type { MigrationExcerptSource } from "./migration-excerpt";
import { previewRedactedMigrationDraft, reviewedRedactedMigrationDraft, type RedactedMigrationDraft } from "./migration-redacted-draft";

export default function MigrationRedactedDraft({ source, disabled, onStage }: {
  source: MigrationExcerptSource; disabled: boolean; onStage: (note: string, title: string) => boolean;
}) {
  const [input, setInput] = useState("");
  const [preview, setPreview] = useState<RedactedMigrationDraft>();
  const [reviewed, setReviewed] = useState(false);
  const [notice, setNotice] = useState("");
  const phrases = () => input.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  function prepare() {
    if (disabled) return;
    try {
      setPreview(previewRedactedMigrationDraft(source, phrases())); setReviewed(false);
      setNotice("Inspect the complete proposed draft for remaining private details.");
    } catch (error) { setPreview(undefined); setReviewed(false); setNotice(String(error)); }
  }
  function stage() {
    if (!preview || !reviewed || disabled) return;
    try {
      const checked = reviewedRedactedMigrationDraft(preview, source, phrases());
      if (!onStage(checked.note, checked.title)) { setNotice("Studio draft was not replaced. The preview remains available."); return; }
      setPreview(undefined); setReviewed(false); setInput("");
    } catch (error) { setPreview(undefined); setReviewed(false); setNotice(String(error)); }
  }
  return <details className="candidate">
    <summary>Prepare a redacted full-conversation draft</summary>
    <p className="muted">Replace exact, case-sensitive phrases in visible message text. The original title and source path are omitted. Review the full result for other private details before opening an unsaved Studio draft. No provider is called.</p>
    <fieldset disabled={disabled}>
      <legend>Local redaction</legend>
      <label>Exact phrases, one per line<textarea className="document-preview" rows={4} maxLength={20_000} autoComplete="off" spellCheck={false}
        value={input} onChange={(event) => { setInput(event.target.value); setPreview(undefined); setReviewed(false); setNotice(""); }} /></label>
      <button type="button" disabled={!input.trim()} onClick={prepare}>Preview redacted draft</button>
      {preview && <>
        <p>{preview.matches.reduce((sum, count) => sum + count, 0)} exact replacement(s) across {preview.matches.length} phrase(s).</p>
        <label>Exact proposed Studio draft<textarea className="document-preview" readOnly rows={12} value={preview.note} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={reviewed} onChange={(event) => setReviewed(event.target.checked)} /> I reviewed the complete proposed draft.</label>
        <button type="button" disabled={!reviewed} onClick={stage}>Open reviewed redacted draft in Studio</button>
        <button type="button" onClick={() => { setPreview(undefined); setReviewed(false); setNotice("Preview discarded."); }}>Discard redacted preview</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
