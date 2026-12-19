import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { instructionLevels, instructionScope, sameInstructionResolution, sameInstructionScope, type InstructionEdit,
  type InstructionHistory, type InstructionResolution } from "./custom-instructions";

export default function CustomInstructions({ connected, disabled, onStage }: {
  connected: boolean; disabled: boolean; onStage: (draft: string) => boolean;
}) {
  const [depth, setDepth] = useState(0);
  const [names, setNames] = useState(["", "", "", "", ""]);
  const [resolved, setResolved] = useState<InstructionResolution | null>(null);
  const [editDepth, setEditDepth] = useState(0);
  const [draft, setDraft] = useState("");
  const [baseline, setBaseline] = useState("");
  const [preview, setPreview] = useState<InstructionEdit | null>(null);
  const [history, setHistory] = useState<InstructionHistory | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const mounted = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const call = <T,>(requestBody: Record<string, unknown>) => invoke<T>("backend_custom_instructions", { requestBody });
  const locked = !connected || disabled || busy;
  const editScope = resolved?.scope.slice(0, editDepth) ?? [];
  function invalidateScope() { setResolved(null); setPreview(null); setHistory(null); setConfirmed(false); setMessage(""); }
  function selectEditor(result: InstructionResolution, selected: number) {
    const content = result.entries[selected]?.content ?? "";
    setEditDepth(selected); setDraft(content); setBaseline(content); setPreview(null); setHistory(null); setConfirmed(false);
  }
  async function load() {
    if (locked || (draft !== baseline && !window.confirm("Discard the unsaved instruction edit and load the selected scope?"))) return;
    setBusy(true); setMessage("");
    try {
      const scope = instructionScope(names, depth);
      const result = await call<InstructionResolution>({ action: "resolve", scope });
      if (!sameInstructionScope(result.scope, scope) || result.entries.length !== scope.length + 1) throw new Error("Invalid scope response.");
      setResolved(result); selectEditor(result, depth); setMessage("Saved scope preferences loaded locally.");
    } catch (error) { setResolved(null); setMessage(String(error)); }
    finally { setBusy(false); }
  }
  function changeEditor(selected: number) {
    if (!resolved || (draft !== baseline && !window.confirm("Discard the unsaved instruction edit?"))) return;
    selectEditor(resolved, selected);
  }
  async function previewEdit(restoredFrom: number | null = null) {
    if (locked || !resolved) return;
    setBusy(true); setPreview(null); setConfirmed(false); setMessage("");
    try {
      const result = await call<InstructionEdit>({ action: "preview", scope: editScope,
        content: restoredFrom === null ? draft : null, restored_from: restoredFrom });
      if (!sameInstructionScope(result.scope, editScope) || result.expected_revision !== resolved.entries[editDepth].revision ||
          result.restored_from !== restoredFrom || (restoredFrom === null && result.content !== draft)) {
        throw new Error("The saved scope changed. Load it again before reviewing an edit.");
      }
      setPreview(result); setMessage("Review the exact new version before saving.");
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  async function save() {
    if (locked || !resolved || !preview || !confirmed || !sameInstructionScope(preview.scope, editScope)) return;
    if (preview.restored_from !== null && draft !== baseline && !window.confirm("Discard the unsaved edit and save the reviewed historical version as a new revision?")) return;
    setBusy(true); setMessage("");
    try {
      await call({ action: "save", scope: preview.scope, content: preview.restored_from === null ? preview.content : null,
        restored_from: preview.restored_from, expected_revision: preview.expected_revision,
        review_sha256: preview.review_sha256, confirmed: true });
      const result = await call<InstructionResolution>({ action: "resolve", scope: resolved.scope });
      setResolved(result); selectEditor(result, editDepth); setMessage("New instruction version saved locally. Existing versions remain available.");
    } catch (error) { setResolved(null); setPreview(null); setConfirmed(false); setMessage(`Save was not confirmed. Load the scope again to check its current version. ${String(error)}`); }
    finally { setBusy(false); }
  }
  async function loadHistory(before: number | null = null) {
    if (locked || !resolved) return;
    setBusy(true); setMessage("");
    try {
      const result = await call<InstructionHistory>({ action: "history", scope: editScope, before });
      if (!sameInstructionScope(result.scope, editScope)) throw new Error("Invalid history response.");
      setHistory(result);
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  async function stage() {
    if (locked || !resolved?.draft || draft !== baseline || preview) return;
    setBusy(true); setMessage("");
    try {
      const latest = await call<InstructionResolution>({ action: "resolve", scope: resolved.scope });
      if (!mounted.current) return;
      if (!sameInstructionResolution(resolved, latest)) throw new Error("Preferences changed. Load and review the scope again.");
      if (!onStage(latest.draft)) setMessage("Chat is busy, a queued draft is selected, or the draft is too long. Nothing was added.");
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Hierarchical custom instructions">
    <h3>Custom instructions</h3>
    <p className="muted">Select an explicit named scope to review its saved preferences and ancestors. Names are local labels and grant no access. Nothing is applied automatically. Never enter credentials or private material.</p>
    <fieldset disabled={locked}>
      <legend>Choose scope</legend>
      <label>Most specific scope<select value={depth} onChange={(event) => { setDepth(Number(event.target.value)); invalidateScope(); }}>
        {instructionLevels.map((level, index) => <option key={level} value={index}>{level}</option>)}
      </select></label>
      {instructionLevels.slice(1, depth + 1).map((level, index) => <label key={level}>{level} name<input maxLength={80} value={names[index]} onChange={(event) => {
        setNames((items) => items.map((name, i) => i === index ? event.target.value : name)); invalidateScope();
      }} /></label>)}
      <button type="button" onClick={() => void load()}>Load scoped instructions</button>
      {resolved && <>
        <h4>Resolved saved preferences</h4>
        {resolved.entries.map((entry) => <article className="candidate" key={entry.level}><strong>{entry.level} · {entry.revision ? `revision ${entry.revision}` : "no saved version"}</strong>
          <pre>{entry.content || "No preference at this level."}</pre></article>)}
        <p className="muted">More specific preferences take precedence where compatible. Safety, permissions, privacy and provider policy remain authoritative.</p>
        <label>Edit scope<select value={editDepth} onChange={(event) => changeEditor(Number(event.target.value))}>
          {resolved.entries.map((entry, index) => <option key={entry.level} value={index}>{entry.level}</option>)}
        </select></label>
        <label>Preference text<textarea className="document-preview" maxLength={2000} value={draft} onChange={(event) => { setDraft(event.target.value); setPreview(null); setConfirmed(false); }} /></label>
        <small>Saving an empty preference creates a new version with no guidance at this level.</small>
        <button type="button" onClick={() => void previewEdit()}>Preview instruction edit</button>
        <button type="button" onClick={() => void loadHistory()}>Load version history</button>
        {history && <section aria-label="Instruction version history">
          {history.versions.length ? history.versions.map((version) => <article className="candidate" key={version.revision}>
            <strong>Revision {version.revision} · {new Date(version.created * 1000).toLocaleString()}</strong><pre>{version.content || "Empty preference"}</pre>
            <button type="button" onClick={() => void previewEdit(version.revision)}>Preview restore of revision {version.revision}</button>
          </article>) : <p>No saved versions at this scope.</p>}
          {history.next_before !== null && <button type="button" onClick={() => void loadHistory(history.next_before)}>Older versions</button>}
        </section>}
        {preview && <section className="candidate" aria-label="Review instruction version"><h4>Review revision {preview.expected_revision + 1}</h4>
          <p>{instructionLevels[preview.scope.length]}{preview.restored_from !== null ? ` · restore from revision ${preview.restored_from}` : ""}</p>
          <label>Exact saved text<textarea className="document-preview" readOnly value={preview.content} /></label>
          <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed this exact version.</label>
          <button type="button" disabled={!confirmed} onClick={() => void save()}>Save reviewed version</button>
          <button type="button" onClick={() => { setPreview(null); setConfirmed(false); }}>Cancel version review</button>
        </section>}
        {resolved.draft && <><label>Exact preferences for an unsent Chat draft<textarea className="document-preview" readOnly value={resolved.draft} /></label>
          <button type="button" disabled={draft !== baseline || Boolean(preview)} onClick={() => void stage()}>Append reviewed preferences to Chat draft</button></>}
      </>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </section>;
}
