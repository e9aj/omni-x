import { useState } from "react";
import { migrationExcerptMatches, previewMigrationExcerpt, type MigrationExcerpt, type MigrationExcerptSource } from "./migration-excerpt";

export default function MigrationExcerpt({ source: rawSource, disabled, onStage, onImport }: {
  source: MigrationExcerptSource; disabled: boolean; onStage: (note: string, title: string) => void;
  onImport: (preview: MigrationExcerpt, destination: string) => Promise<void>;
}) {
  // Textareas normalise line endings. The importer uses the same UTF-16 offsets.
  const source = { ...rawSource, content: rawSource.content.replace(/\r\n?/g, "\n") };
  const [selection, setSelection] = useState<{ source: string; start: number; end: number }>({ source: "", start: 0, end: 0 });
  const [preview, setPreview] = useState<MigrationExcerpt | null>(null);
  const [message, setMessage] = useState("");
  const [destination, setDestination] = useState("");
  const [confirming, setConfirming] = useState(false);
  const range = selection.source === source.content ? selection : { start: 0, end: 0 };
  const current = preview && migrationExcerptMatches(preview, source, range.start, range.end) ? preview : null;
  function prepare() {
    try { setPreview(previewMigrationExcerpt(source, range.start, range.end)); setMessage(""); setConfirming(false); }
    catch (error) { setPreview(null); setMessage(error instanceof Error ? error.message : "Could not prepare the excerpt."); }
  }
  function stage() {
    if (disabled || !current || !migrationExcerptMatches(current, source, range.start, range.end)) return;
    onStage(current.note, current.title);
  }
  function importExcerpt() {
    if (disabled || !current || !destination.trim() || !migrationExcerptMatches(current, source, range.start, range.end)) return;
    if (!confirming) { setConfirming(true); return; }
    setConfirming(false);
    void onImport(current, destination.trim());
  }
  return <details className="candidate">
    <summary>Prepare a smaller conversation excerpt</summary>
    <p className="muted">Select up to 8,000 characters from the inspected note, excluding the source footer. Preview the exact excerpt before creating a new Brain note or opening Studio. The excerpt omits the source path and other unselected text.</p>
    <fieldset disabled={disabled}>
      <legend>Local excerpt selection</legend>
      <label>Inspected note text<textarea className="document-preview" readOnly rows={10} value={source.content} onSelect={(event) => {
        const { selectionStart: start, selectionEnd: end } = event.currentTarget;
        setSelection({ source: source.content, start, end }); setPreview(null); setMessage(""); setConfirming(false);
      }} /></label>
      <button type="button" disabled={range.start === range.end} onClick={prepare}>Preview selected excerpt draft</button>
      {current && <><label>Exact excerpt note<textarea className="document-preview" readOnly rows={10} value={current.note} /></label>
        <button type="button" onClick={stage}>Open reviewed excerpt in Studio</button>
        <label>New Brain note path<input value={destination} maxLength={400} onChange={(event) => { setDestination(event.target.value); setConfirming(false); }} placeholder="Imports/excerpt.md" /></label>
        {confirming && <p role="status">Create only the exact excerpt above at {destination.trim()}? Existing notes will be preserved. No provider will be called.</p>}
        <button type="button" disabled={!destination.trim()} onClick={importExcerpt}>{confirming ? "Confirm excerpt import" : "Review excerpt import"}</button>
        {confirming && <button type="button" onClick={() => setConfirming(false)}>Cancel excerpt import</button>}
        <button type="button" onClick={() => setPreview(null)}>Discard excerpt preview</button></>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
