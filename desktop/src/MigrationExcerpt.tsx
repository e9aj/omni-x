import { useEffect, useState } from "react";
import { migrationExcerptMatches, previewMigrationExcerptRanges, type MigrationExcerpt, type MigrationExcerptRange, type MigrationExcerptSource } from "./migration-excerpt";
import MigrationRedactedDraft from "./MigrationRedactedDraft";
import MigrationMessageSelection from "./MigrationMessageSelection";
import MigrationMessageWindow from "./MigrationMessageWindow";
import MigrationSourceComparison from "./MigrationSourceComparison";
import type { RedactedMigrationDraft } from "./migration-redacted-draft";
import type { WindowDraft } from "./migration-message-window";
import type { MultiWindowDraft } from "./migration-multi-window";
import type { LongMessageDraft } from "./migration-long-message";

export default function MigrationExcerpt({ path, source: rawSource, disabled, onStage, onImport, onImportRedacted, onImportWindow, onImportMultiWindow, onImportFragment }: {
  path: string; source: MigrationExcerptSource; disabled: boolean; onStage: (note: string, title: string) => boolean;
  onImport: (preview: MigrationExcerpt, destination: string) => Promise<void>;
  onImportRedacted: (preview: RedactedMigrationDraft, destination: string) => Promise<void>;
  onImportWindow: (draft: WindowDraft, destination: string) => Promise<void>;
  onImportMultiWindow: (draft: MultiWindowDraft, destination: string) => Promise<void>;
  onImportFragment: (draft: LongMessageDraft, destination: string) => Promise<void>;
}) {
  // Textareas normalise line endings. The importer uses the same UTF-16 offsets.
  const source = { ...rawSource, content: rawSource.content.replace(/\r\n?/g, "\n") };
  const [selection, setSelection] = useState<{ source: string; start: number; end: number }>({ source: "", start: 0, end: 0 });
  const [ranges, setRanges] = useState<MigrationExcerptRange[]>([]);
  const [preview, setPreview] = useState<MigrationExcerpt | null>(null);
  const [message, setMessage] = useState("");
  const [destination, setDestination] = useState("");
  const [confirming, setConfirming] = useState(false);
  useEffect(() => { setRanges([]); setPreview(null); setConfirming(false); setMessage(""); }, [rawSource.content, rawSource.source_sha256, rawSource.conversation_id]);
  const range = selection.source === source.content ? selection : { start: 0, end: 0 };
  const current = preview && migrationExcerptMatches(preview, source, preview.start, preview.end) ? preview : null;
  function addPassage() {
    try {
      const next = [...ranges, { start: range.start, end: range.end }].sort((a, b) => a.start - b.start);
      previewMigrationExcerptRanges(source, next);
      setRanges(next); setPreview(null); setConfirming(false); setMessage("");
      setSelection({ source: "", start: 0, end: 0 });
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not add this passage."); }
  }
  function prepare() {
    try { setPreview(previewMigrationExcerptRanges(source, ranges)); setMessage(""); setConfirming(false); }
    catch (error) { setPreview(null); setMessage(error instanceof Error ? error.message : "Could not prepare the excerpt."); }
  }
  function stage() {
    if (disabled || !current || !migrationExcerptMatches(current, source, current.start, current.end)) return;
    onStage(current.note, current.title);
  }
  function importExcerpt() {
    if (disabled || !current || !destination.trim() || !migrationExcerptMatches(current, source, current.start, current.end)) return;
    if (!confirming) { setConfirming(true); return; }
    setConfirming(false);
    void onImport(current, destination.trim());
  }
  return <>
  <MigrationSourceComparison key={path + ":" + rawSource.conversation_id + ":" + rawSource.source_sha256} path={path} source={rawSource} disabled={disabled} />
  <MigrationMessageWindow key={path + ":" + source.conversation_id + ":" + source.source_sha256} path={path} source={source} disabled={disabled} onStage={onStage} onImport={onImportWindow} onImportMulti={onImportMultiWindow} onImportFragment={onImportFragment} />
  <MigrationMessageSelection key={source.conversation_id + ":" + source.source_sha256} source={source} disabled={disabled} onStage={onStage} onImport={onImport} />
  <MigrationRedactedDraft key={source.conversation_id + ":" + source.source_sha256} source={source} disabled={disabled} onStage={onStage} onImport={onImportRedacted} />
  <details className="candidate">
    <summary>Prepare a smaller conversation excerpt</summary>
    <p className="muted">Select up to ten passages totalling 8,000 characters from the inspected note, excluding the source footer. Preview the exact excerpt before creating a new Brain note or opening Studio. Unselected text and the source path are omitted.</p>
    <fieldset disabled={disabled}>
      <legend>Local excerpt selection</legend>
      <label>Inspected note text<textarea className="document-preview" readOnly rows={10} value={source.content} onSelect={(event) => {
        const { selectionStart: start, selectionEnd: end } = event.currentTarget;
        setSelection({ source: source.content, start, end }); setPreview(null); setMessage(""); setConfirming(false);
      }} /></label>
      <button type="button" disabled={range.start === range.end || ranges.length >= 10} onClick={addPassage}>Add selected passage</button>
      {ranges.map((item, index) => <div key={`${item.start}:${item.end}`}><p>Passage {index + 1} · positions {item.start}–{item.end}</p>
        <button type="button" onClick={() => { setRanges((items) => items.filter((_, i) => i !== index)); setPreview(null); setConfirming(false); }}>Remove passage {index + 1}</button></div>)}
      <button type="button" disabled={!ranges.length} onClick={prepare}>Preview selected excerpt draft</button>
      {current && <><label>Exact excerpt note<textarea className="document-preview" readOnly rows={10} value={current.note} /></label>
        <button type="button" onClick={stage}>Open reviewed excerpt in Studio</button>
        <label>New Brain note path<input value={destination} maxLength={400} onChange={(event) => { setDestination(event.target.value); setConfirming(false); }} placeholder="Imports/excerpt.md" /></label>
        {confirming && <p role="status">Create only the exact excerpt above at {destination.trim()}? Existing notes will be preserved. No provider will be called.</p>}
        <button type="button" disabled={!destination.trim()} onClick={importExcerpt}>{confirming ? "Confirm excerpt import" : "Review excerpt import"}</button>
        {confirming && <button type="button" onClick={() => setConfirming(false)}>Cancel excerpt import</button>}
        <button type="button" onClick={() => setPreview(null)}>Discard excerpt preview</button></>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details></>;
}
