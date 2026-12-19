import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { compareMigrationSavedNote, type MigrationSavedNoteSource } from "./migration-saved-note-check";
import MigrationDuplicateCheck from "./MigrationDuplicateCheck";

export default function MigrationSavedNoteCheck({ source, sourcePath, disabled }: {
  source: MigrationSavedNoteSource; sourcePath: string; disabled: boolean;
}) {
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState("");
  const current = useRef({ source, sourcePath, path, disabled });
  current.current = { source, sourcePath, path, disabled };
  async function check() {
    const destination = path.trim();
    if (disabled || busy || !destination || destination.length > 400 || /[\u0000-\u001f\u007f]/u.test(destination)) return;
    const matches = () => !current.current.disabled && current.current.path.trim() === destination &&
      current.current.sourcePath === sourcePath && current.current.source.conversation_id === source.conversation_id &&
      current.current.source.source_sha256 === source.source_sha256 && current.current.source.content === source.content;
    setBusy(true); setResult("");
    try {
      const fresh = await invoke<unknown>("backend_brain_inspect_conversation", {
        path: sourcePath, conversationId: source.conversation_id, sourceSha256: source.source_sha256,
      });
      if (!matches()) return;
      // Compare the fresh source before reading the chosen Brain note.
      compareMigrationSavedNote(source, fresh, destination, { path: destination, content: source.content });
      const note = await invoke<unknown>("backend_brain_note", { path: destination });
      if (!matches()) return;
      const comparison = compareMigrationSavedNote(source, fresh, destination, note);
      setResult(comparison === "exact_match" ? "The saved Brain note exactly matches the freshly inspected bounded conversation and source footer. Nothing was changed." : "The saved Brain note differs from the freshly inspected source. Nothing was changed.");
    } catch {
      if (matches()) setResult("The source or Brain note could not be verified. Reinspect the export and check the note path. Nothing was changed.");
    } finally { setBusy(false); }
  }
  return <details className="candidate">
    <summary>Check an existing imported Brain note</summary>
    <p className="muted">Compare a chosen saved note with this exact export and conversation, including its source footer. This read-only check cannot change notes or clear uncertain import locks.</p>
    <label>Existing Brain note path<input maxLength={400} value={path} disabled={disabled || busy} onChange={(event) => { setPath(event.target.value); setResult(""); }} /></label>
    <button type="button" disabled={disabled || busy || !path.trim()} onClick={() => void check()}>{busy ? "Checking locally…" : "Compare saved note with source"}</button>
    {result && <p role="status">{result}</p>}
    <MigrationDuplicateCheck key={`${sourcePath}:${source.source_sha256}:${source.conversation_id}`}
      source={source} sourcePath={sourcePath} disabled={disabled || busy} onChoose={(chosen) => { setPath(chosen); setResult(""); }} />
  </details>;
}
