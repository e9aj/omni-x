import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { checkMarkdownImport, type MarkdownImportCheck as Result, type MarkdownImportFingerprint, type MarkdownImportScope } from "./markdown-import-check";

const LABELS: Record<Result, string> = {
  exact: "The saved Brain note exactly matches the freshly reconstructed import.",
  different: "The saved Brain note differs from the freshly reconstructed import.",
  missing: "The chosen Brain note was not found.",
  unavailable: "The chosen Brain note could not be checked.",
};

export function MarkdownImportCheck({ sourcePath, fingerprint, scope, suggestedDestination, disabled }: {
  sourcePath: string; fingerprint: MarkdownImportFingerprint; scope: MarkdownImportScope;
  suggestedDestination: string; disabled: boolean;
}) {
  const [destination, setDestination] = useState(suggestedDestination);
  const [result, setResult] = useState<Result>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const context = JSON.stringify([sourcePath, fingerprint.source_sha256, fingerprint.note_sha256,
    fingerprint.note_bytes, fingerprint.characters, scope]);
  const live = useRef({ context, destination, disabled });
  live.current = { context, destination, disabled };
  useEffect(() => {
    generation.current++; setDestination(suggestedDestination); setResult(undefined); setNotice(""); setBusy(false);
    return () => { generation.current++; };
    // A new inspected source or scope starts a new check.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [context]);
  async function check() {
    const path = destination.trim();
    if (disabled || busy || !path) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && live.current.context === context &&
      live.current.destination.trim() === path && !live.current.disabled;
    setBusy(true); setResult(undefined); setNotice("Reopening the inspected source and chosen Brain note locally…");
    try {
      const checked = await checkMarkdownImport(sourcePath, fingerprint, scope, path,
        (source, sha, selection) => selection.kind === "full"
          ? invoke("backend_brain_inspect_markdown", { path: source })
          : invoke("backend_brain_inspect_markdown_selection", { path: source, sourceSha256: sha,
            firstPage: selection.first, lastPage: selection.last, pages: selection.pages }),
        (notePath) => invoke("backend_brain_note", { path: notePath }), current);
      if (current()) { setResult(checked); setNotice(LABELS[checked]); }
    } catch {
      if (current()) setNotice("The original source or chosen scope could not be verified. Inspect the exact source again. Nothing was changed.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Check an existing Markdown import</summary>
    <p>Compare a chosen Brain note against the currently inspected {scope.kind === "full" ? "complete file" : "selected pages"}. After a restart, inspect the original file and select the same pages first. This read-only check never changes notes or recovery locks.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Local import verification</legend>
      <label>Existing Brain note path<input maxLength={400} value={destination} onChange={event => {
        setDestination(event.target.value); setResult(undefined); setNotice("");
      }} /></label>
      <button type="button" disabled={!destination.trim()} onClick={() => void check()}>Check source and saved note</button>
      {result && <p>Result applies to {destination.trim()} at the time of the check.</p>}
    </fieldset>
    <p role="status">{notice}</p>
  </details>;
}
