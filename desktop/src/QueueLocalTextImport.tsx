import { useEffect, useRef, useState } from "react";
import { validateSelectedQueueFiles, type SelectedQueueTextFile } from "./queued-note-attachment";
import { inspectQueueTextFile } from "./queue-local-text-file";

export default function QueueLocalTextImport({ selected, disabled, onSelect }: {
  selected: SelectedQueueTextFile[]; disabled: boolean; onSelect: (files: SelectedQueueTextFile[]) => void;
}) {
  const [preview, setPreview] = useState<SelectedQueueTextFile | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ selected, disabled });
  latest.current = { selected, disabled };
  useEffect(() => () => { generation.current++; }, []);
  async function inspect(file?: File) {
    const ticket = ++generation.current;
    setPreview(null); setNotice("");
    if (!file) return;
    setBusy(true);
    try {
      const result = await inspectQueueTextFile(file);
      if (ticket !== generation.current || latest.current.disabled) return;
      if (!validateSelectedQueueFiles([...latest.current.selected, result])) throw new Error("Select up to three distinct files, totalling at most 8,000 bytes.");
      setPreview(result);
    }
    catch (error) { if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The file could not be read."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  function select() {
    if (!preview || disabled || !validateSelectedQueueFiles([...selected, preview])) return;
    onSelect([...selected, preview]); setPreview(null); setNotice("Reviewed file added to the next queued follow-up.");
  }
  return <section aria-label="Import local text files for the queue" className="candidate">
    <label>Choose a local text or Markdown file (up to 4,000 bytes)
      <input type="file" accept=".txt,.md,.markdown" disabled={disabled || busy || selected.length >= 3} onChange={event => {
        const file = event.currentTarget.files?.[0]; event.currentTarget.value = ""; void inspect(file);
      }} />
    </label>
    <p className="muted">Select up to three files, at most 8,000 bytes combined. Review each file before adding it. Queueing stores protected copies with their names and digests. Recovery lists metadata until you request a preview. Before sending, OMNI-X checks every copy again and applies current provider permissions. File text enters the chat transcript and provider request. No source file path is retained.</p>
    {preview && <><pre aria-label="Selected file preview">{preview.content}</pre><small>{preview.name} · SHA-256 {preview.sha256}</small>
      <button type="button" disabled={disabled || busy} onClick={select}>Add reviewed file</button>
      <button type="button" onClick={() => setPreview(null)}>Discard preview</button></>}
    {selected.length > 0 && <ol>{selected.map((file, index) => <li key={file.name}>
      <details><summary>{file.name} · SHA-256 {file.sha256}</summary><pre>{file.content}</pre></details>
      <button type="button" disabled={disabled} onClick={() => { onSelect(selected.filter((_, i) => i !== index)); setNotice("File removed from selection."); }}>Remove {file.name}</button>
    </li>)}</ol>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
