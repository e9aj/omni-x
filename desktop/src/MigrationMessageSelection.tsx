import { useState } from "react";
import type { MigrationExcerpt, MigrationExcerptSource } from "./migration-excerpt";
import { parseMigrationVisibleMessages } from "./migration-redacted-draft";
import { previewMigrationMessages, reviewedMigrationMessages } from "./migration-message-selection";

export default function MigrationMessageSelection({ source, disabled, onStage, onImport }: {
  source: MigrationExcerptSource; disabled: boolean; onStage: (note: string, title: string) => boolean;
  onImport: (preview: MigrationExcerpt, destination: string) => Promise<void>;
}) {
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState<MigrationExcerpt | null>(null);
  const [reviewed, setReviewed] = useState(false);
  const [destination, setDestination] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [notice, setNotice] = useState("");
  let parsed: ReturnType<typeof parseMigrationVisibleMessages> | null = null;
  try { parsed = parseMigrationVisibleMessages(source); } catch { /* Unsupported source cannot be selected. */ }
  if (!parsed) return null;
  let current: MigrationExcerpt | null = null;
  if (preview) {
    try { current = reviewedMigrationMessages(preview, source, selected); } catch { /* Require a fresh preview. */ }
  }
  function toggle(index: number, checked: boolean) {
    setSelected((items) => checked ? [...items, index].sort((a, b) => a - b) : items.filter((item) => item !== index));
    setPreview(null); setReviewed(false); setConfirming(false); setNotice("");
  }
  function prepare() {
    try {
      setPreview(previewMigrationMessages(source, selected)); setReviewed(false); setConfirming(false);
      setNotice("Inspect the exact proposed note before opening or importing it.");
    } catch (error) { setPreview(null); setNotice(error instanceof Error ? error.message : "Preview unavailable."); }
  }
  function stage() {
    if (disabled || !current || !reviewed) return;
    try {
      const checked = reviewedMigrationMessages(current, source, selected);
      if (onStage(checked.note, checked.title)) setNotice("Reviewed messages opened as an unsaved Studio draft.");
      else setNotice("The existing Studio draft was preserved.");
    } catch { setNotice("The source changed. Preview the messages again."); setReviewed(false); setConfirming(false); }
  }
  function importSelection() {
    if (disabled || !current || !reviewed || !destination.trim()) return;
    if (!confirming) { setConfirming(true); return; }
    try {
      const checked = reviewedMigrationMessages(current, source, selected);
      setConfirming(false);
      void onImport(checked, destination.trim());
    } catch { setNotice("The source changed. Preview the messages again."); setReviewed(false); setConfirming(false); }
  }
  return <details className="candidate">
    <summary>Select complete conversation messages</summary>
    <p className="muted">Choose up to ten visible messages, totalling 8,000 characters including their formatting. Only the selected messages enter the draft. The source title and file path are omitted.</p>
    {parsed.truncated && <p role="alert">The source preview was truncated at the local import limit. Only available messages can be selected.</p>}
    <fieldset disabled={disabled}>
      <legend>Visible messages</legend>
      <ol>{parsed.messages.map((message, index) => <li key={index}>
        <label className="checkbox-row"><input type="checkbox" checked={selected.includes(index)}
          disabled={!selected.includes(index) && selected.length >= 10} onChange={(event) => toggle(index, event.target.checked)} />
          Message {index + 1} · {message.role} · {message.text.length.toLocaleString()} characters</label>
        <details><summary>Inspect message {index + 1}</summary><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "20rem", overflow: "auto" }}>{message.text}</pre></details>
      </li>)}</ol>
      <button type="button" disabled={!selected.length} onClick={prepare}>Preview selected messages</button>
      {current && <>
        <label>Exact proposed note<textarea className="document-preview" readOnly rows={12} value={current.note} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={reviewed} onChange={(event) => { setReviewed(event.target.checked); setConfirming(false); }} /> I reviewed the complete proposed note.</label>
        <button type="button" disabled={!reviewed} onClick={stage}>Open reviewed messages in Studio</button>
        <label>New Brain note path<input value={destination} maxLength={400} onChange={(event) => { setDestination(event.target.value); setConfirming(false); }} placeholder="Imports/selected-messages.md" /></label>
        {confirming && <p role="status">Create this exact reviewed note at {destination.trim()}? Existing notes will be preserved. No provider will be called.</p>}
        <button type="button" disabled={!reviewed || !destination.trim()} onClick={importSelection}>{confirming ? "Confirm message import" : "Review message import"}</button>
        {confirming && <button type="button" onClick={() => setConfirming(false)}>Cancel message import</button>}
      </>}
      {!!selected.length && <button type="button" onClick={() => { setSelected([]); setPreview(null); setReviewed(false); setConfirming(false); setNotice("Selection cleared."); }}>Clear message selection</button>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
