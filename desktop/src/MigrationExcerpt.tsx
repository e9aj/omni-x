import { useState } from "react";
import { migrationExcerptMatches, previewMigrationExcerpt, type MigrationExcerpt, type MigrationExcerptSource } from "./migration-excerpt";

export default function MigrationExcerpt({ source, disabled, onStage }: {
  source: MigrationExcerptSource; disabled: boolean; onStage: (note: string, title: string) => void;
}) {
  const [selection, setSelection] = useState<{ source: string; start: number; end: number }>({ source: "", start: 0, end: 0 });
  const [preview, setPreview] = useState<MigrationExcerpt | null>(null);
  const [message, setMessage] = useState("");
  const range = selection.source === source.content ? selection : { start: 0, end: 0 };
  const current = preview && migrationExcerptMatches(preview, source, range.start, range.end) ? preview : null;
  function prepare() {
    try { setPreview(previewMigrationExcerpt(source, range.start, range.end)); setMessage(""); }
    catch (error) { setPreview(null); setMessage(error instanceof Error ? error.message : "Could not prepare the excerpt."); }
  }
  function stage() {
    if (disabled || !current || !migrationExcerptMatches(current, source, range.start, range.end)) return;
    onStage(current.note, current.title);
  }
  return <details className="candidate">
    <summary>Prepare a smaller conversation excerpt</summary>
    <p className="muted">Select up to 8,000 characters from the inspected note, excluding the source footer. Preview the exact new draft before opening Studio. This does not import or send anything. The draft omits the source path and other unselected text.</p>
    <fieldset disabled={disabled}>
      <legend>Local excerpt selection</legend>
      <label>Inspected note text<textarea className="document-preview" readOnly rows={10} value={source.content} onSelect={(event) => {
        const { selectionStart: start, selectionEnd: end } = event.currentTarget;
        setSelection({ source: source.content, start, end }); setPreview(null); setMessage("");
      }} /></label>
      <button type="button" disabled={range.start === range.end} onClick={prepare}>Preview selected excerpt draft</button>
      {current && <><label>Exact Studio draft<textarea className="document-preview" readOnly rows={10} value={current.note} /></label>
        <button type="button" onClick={stage}>Open reviewed excerpt in Studio</button>
        <button type="button" onClick={() => setPreview(null)}>Discard excerpt preview</button></>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
