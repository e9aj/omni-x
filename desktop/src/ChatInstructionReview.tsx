import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { chatInstructionSelection, instructionLevels, instructionScope, sameInstructionScope,
  type ChatInstructionSelection, type InstructionResolution } from "./custom-instructions";

export default function ChatInstructionReview({ connected, disabled, selection, onSelect }: {
  connected: boolean; disabled: boolean; selection: ChatInstructionSelection | null;
  onSelect: (selection: ChatInstructionSelection | null) => void;
}) {
  const [depth, setDepth] = useState(0);
  const [names, setNames] = useState(["", "", "", "", ""]);
  const [review, setReview] = useState<InstructionResolution | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const mounted = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const locked = !connected || disabled || busy;
  function invalidate() { setReview(null); setMessage(""); onSelect(null); }
  async function load() {
    if (locked) return;
    invalidate(); setBusy(true);
    try {
      const scope = instructionScope(names, depth);
      const result = await invoke<InstructionResolution>("backend_custom_instructions", { requestBody: { action: "resolve", scope } });
      if (!mounted.current) return;
      if (!sameInstructionScope(result.scope, scope)) throw new Error("The returned scope could not be verified.");
      chatInstructionSelection(result, scope);
      setReview(result); setMessage("Review the exact preferences below before selecting them.");
    } catch (error) { if (mounted.current) setMessage(String(error)); }
    finally { if (mounted.current) setBusy(false); }
  }
  function select() {
    if (locked || !review) return;
    try {
      onSelect(chatInstructionSelection(review, instructionScope(names, depth)));
      setMessage("Selected for the next direct Chat send only.");
    } catch (error) { invalidate(); setMessage(String(error)); }
  }
  return <details className="saved-prompt-library">
    <summary>Next-message preferences{selection ? " · selected" : ""}</summary>
    <p className="muted">Review saved preferences for one direct Chat request. They are ordinary user context and cannot change permissions, spending or safety policy. Queued messages and goals do not inherit them.</p>
    <fieldset disabled={locked}>
      <legend>Choose instruction scope</legend>
      <label>Most specific scope<select value={depth} onChange={(event) => { setDepth(Number(event.target.value)); invalidate(); }}>
        {instructionLevels.map((level, index) => <option key={level} value={index}>{level}</option>)}
      </select></label>
      {instructionLevels.slice(1, depth + 1).map((level, index) => <label key={level}>{level} name<input maxLength={80} value={names[index]} onChange={(event) => {
        const value = event.target.value; setNames((items) => items.map((name, i) => i === index ? value : name)); invalidate();
      }} /></label>)}
      <button type="button" onClick={() => void load()}>Review saved preferences</button>
      {review && <>
        <pre>{review.draft}</pre>
        <p className="muted">Resolution SHA-256 {review.resolution_sha256}</p>
        <button type="button" onClick={select}>Use for next direct send</button>
      </>}
      {selection && <button type="button" onClick={() => { onSelect(null); setMessage("Selection cleared."); }}>Clear selection</button>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
