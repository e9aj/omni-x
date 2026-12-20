import { useState } from "react";
import type { SelectedQueueTextFile } from "./queued-note-attachment";
import { inspectQueueTextFile } from "./queue-local-text-file";

export default function QueueLocalTextImport({ selected, disabled, onSelect }: {
  selected: SelectedQueueTextFile | null; disabled: boolean; onSelect: (file: SelectedQueueTextFile | null) => void;
}) {
  const [preview, setPreview] = useState<SelectedQueueTextFile | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function inspect(file?: File) {
    setPreview(null); onSelect(null); setNotice("");
    if (!file) return;
    setBusy(true);
    try { setPreview(await inspectQueueTextFile(file)); }
    catch (error) { setNotice(error instanceof Error ? error.message : "The file could not be read."); }
    finally { setBusy(false); }
  }
  return <section aria-label="Import a local text file for the queue" className="candidate">
    <label>Choose a local text or Markdown file (up to 4,000 bytes)
      <input type="file" accept=".txt,.md,.markdown" disabled={disabled || busy} onChange={event => {
        const file = event.currentTarget.files?.[0]; event.currentTarget.value = ""; void inspect(file);
      }} />
    </label>
    <p className="muted">Only the selected file is read. Queueing stores an encrypted copy in the local queue, alongside its name and digest. Recovery lists metadata only until you request a preview. Before sending, OMNI-X checks the protected copy again and applies current provider permissions. Sending includes the file text in the chat transcript and provider request. No source file path is retained.</p>
    {preview && <><pre aria-label="Selected file preview">{preview.content}</pre><small>{preview.name} · SHA-256 {preview.sha256}</small>
      <button type="button" disabled={disabled || busy} onClick={() => { onSelect(preview); setPreview(null); setNotice("Reviewed file selected for the next queued follow-up."); }}>Select reviewed file</button>
      <button type="button" onClick={() => setPreview(null)}>Discard preview</button></>}
    {selected && <p>{selected.name} selected. <button type="button" disabled={disabled} onClick={() => { onSelect(null); setNotice("File selection cleared."); }}>Remove selected file</button></p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
