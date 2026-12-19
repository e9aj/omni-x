import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { compareMigrationSavedNote, type MigrationSavedNoteSource } from "./migration-saved-note-check";
import { requireMigrationBodyReview, requireMigrationDuplicateResult } from "./migration-duplicate-check";

export default function MigrationDuplicateCheck({ source, sourcePath, disabled, onChoose }: {
  source: MigrationSavedNoteSource; sourcePath: string; disabled: boolean; onChoose: (path: string) => void;
}) {
  const [folder, setFolder] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ReturnType<typeof requireMigrationDuplicateResult> | null>(null);
  const [message, setMessage] = useState("");
  const [review, setReview] = useState<{ path: string; content: string } | null>(null);
  const current = useRef({ source, sourcePath, folder, disabled });
  current.current = { source, sourcePath, folder, disabled };

  async function search() {
    const scope = folder.trim();
    if (disabled || busy || !sourcePath || !window.confirm(`Inspect Markdown notes directly inside ${scope || "the Brain root"} for exact copies or identical generated bodies with different source footers? Up to 200 notes and 20 MB are read locally. Subfolders are excluded. Nothing is modified.`)) return;
    const matches = () => !current.current.disabled && current.current.folder.trim() === scope &&
      current.current.sourcePath === sourcePath && current.current.source.conversation_id === source.conversation_id &&
      current.current.source.source_sha256 === source.source_sha256 && current.current.source.content === source.content;
    setBusy(true); setResult(null); setMessage(""); setReview(null);
    try {
      const value = await invoke<unknown>("backend_brain_find_conversation_duplicates", {
        path: sourcePath, conversationId: source.conversation_id, sourceSha256: source.source_sha256, folder: scope,
      });
      if (!matches()) return;
      setResult(requireMigrationDuplicateResult(value, source, scope));
    } catch {
      if (matches()) setMessage("The exact source or selected folder could not be checked. Verify the folder and reinspect the export. Nothing was changed.");
    } finally { setBusy(false); }
  }

  async function reviewBody(path: string) {
    const scope = folder.trim();
    if (disabled || busy || !sourcePath || !result?.body_matches.includes(path)) return;
    if (!window.confirm(`Read the current source and ${path} for a local, read-only comparison? Nothing will be changed.`)) return;
    const matches = () => !current.current.disabled && current.current.folder.trim() === scope &&
      current.current.sourcePath === sourcePath && current.current.source.conversation_id === source.conversation_id &&
      current.current.source.source_sha256 === source.source_sha256 && current.current.source.content === source.content;
    setBusy(true); setReview(null); setMessage("");
    try {
      const fresh = await invoke<unknown>("backend_brain_inspect_conversation", {
        path: sourcePath, conversationId: source.conversation_id, sourceSha256: source.source_sha256,
      });
      if (!matches()) return;
      // Verify the source before requesting the explicitly selected note.
      compareMigrationSavedNote(source, fresh, path, { path, content: source.content });
      const note = await invoke<unknown>("backend_brain_note", { path });
      if (!matches()) return;
      setReview({ path, content: requireMigrationBodyReview(source, fresh, path, note) });
    } catch {
      if (matches()) setMessage("The source or saved note changed or could not be checked. Search again. Nothing was changed.");
    } finally { setBusy(false); }
  }

  return <details className="candidate">
    <summary>Find copies in a Brain folder</summary>
    <p className="muted">This optional local check compares the bounded import and its source footer. Identical generated bodies with different source footers are shown separately for review. Only the selected folder is checked, without subfolders.</p>
    <label>Brain folder relative to root (leave empty for root)<input value={folder} maxLength={360} disabled={disabled || busy} onChange={(event) => {
      setFolder(event.target.value); setResult(null); setMessage(""); setReview(null);
    }} /></label>
    <button type="button" disabled={disabled || busy} onClick={() => void search()}>{busy ? "Checking local notes…" : "Review folder and search"}</button>
    {message && <p role="status">{message}</p>}
    {result && <div role="status">
      <p>{result.checked} notes checked. {result.skipped ? `${result.skipped} could not be checked; results may be incomplete.` : "Folder check completed."} {result.matches.length} exact match(es).</p>
      {result.matches.map((path) => <button type="button" key={path} disabled={disabled || busy} onClick={() => onChoose(path)}>Use matching path {path}</button>)}
      {!!result.body_matches.length && <p>{result.body_matches.length} identical generated body match(es) with different provenance. These are unverified and cannot resolve an uncertain import.</p>}
      {result.body_matches.map((path) => <button type="button" key={path} disabled={disabled || busy} onClick={() => void reviewBody(path)}>Review different provenance {path}</button>)}
    </div>}
    {review && <section aria-label="Read-only existing note review"><p>Existing note: {review.path}. Its generated body matches the current source. The source footer differs. This does not verify the original provenance or resolve an import lock.</p><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "20rem", overflow: "auto" }}>{review.content}</pre><button type="button" onClick={() => setReview(null)}>Close review</button></section>}
  </details>;
}
