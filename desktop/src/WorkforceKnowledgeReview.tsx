import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { addWorkforceNote, checkedWorkforceRoute, fingerprintWorkforceNote, validWorkforceNotePath, type WorkforceKnowledge, type WorkforceKnowledgeRoute } from "./workforce-knowledge";

export default function WorkforceKnowledgeReview({ value, onChange, disabled, external }: {
  value?: WorkforceKnowledge; onChange: (value?: WorkforceKnowledge) => void; disabled: boolean; external: boolean;
}) {
  const notes = value?.notes ?? [];
  const [path, setPath] = useState("");
  const [review, setReview] = useState<Awaited<ReturnType<typeof fingerprintWorkforceNote>>>();
  const [route, setRoute] = useState<WorkforceKnowledgeRoute>();
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ disabled, external, path });
  live.current = { disabled, external, path };
  useEffect(() => () => { generation.current++; }, []);
  useEffect(() => {
    if (disabled || external) { generation.current++; setBusy(false); setReview(undefined); setAcknowledged(false); }
  }, [disabled, external]);
  async function inspect() {
    const target = path.trim();
    if (disabled || external || busy || !validWorkforceNotePath(target)) return;
    const ticket = ++generation.current;
    setBusy(true); setReview(undefined); setAcknowledged(false); setNotice("Reading the selected local note…");
    try {
      const settings = await invoke<{ workforce_knowledge_route?: unknown }>("backend_settings");
      const destination = checkedWorkforceRoute(settings.workforce_knowledge_route);
      if (value && JSON.stringify(value.route) !== JSON.stringify(destination)) throw new Error("The configured provider changed. Remove the earlier notes and review them again.");
      const raw = await invoke<unknown>("backend_brain_note", { path: target });
      const checked = await fingerprintWorkforceNote(target, raw);
      if (ticket !== generation.current || live.current.disabled || live.current.external || live.current.path.trim() !== target) return;
      setReview(checked); setRoute(destination); setNotice("Review the exact text and provider before adding it to this run.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The selected note could not be verified.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Review shared Brain notes for this run</summary>
    <p className="muted">Optional. Up to three local notes, 8,000 UTF-8 bytes total. The configured provider receives the reviewed text for each specialist. Notes are checked again at dispatch. External specialist connections are unavailable with these notes. References are not saved to the team. Provider responses may quote the notes.</p>
    {external && <p role="status">Turn off external delegation and remove specialist connections and model overrides to review notes.</p>}
    <label>Brain note path<input value={path} maxLength={400} disabled={disabled || external || busy}
      onKeyDown={(event) => { if (event.key === "Enter") event.preventDefault(); }}
      onChange={(event) => { generation.current++; setPath(event.target.value); setReview(undefined); setAcknowledged(false); setNotice(""); }} /></label>
    <button type="button" disabled={disabled || external || busy || !validWorkforceNotePath(path.trim()) || notes.length >= 3}
      onClick={() => void inspect()}>{busy ? "Reading locally…" : "Read note for review"}</button>
    {review && route && <div>
      <p>Configured destination · {route.provider} / {route.model} · route {route.sha256.slice(0, 12)}</p>
      <label>Exact note text<textarea className="document-preview" readOnly value={review.content} /></label>
      <p className="muted">{review.reference.bytes} UTF-8 bytes · SHA-256 {review.reference.sha256}</p>
      <label className="checkbox-row"><input type="checkbox" checked={acknowledged} disabled={disabled || external}
        onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed this text and authorise sharing it with the configured provider for this run.</label>
      <button type="button" disabled={!acknowledged || disabled || external} onClick={() => {
        try {
          onChange({ version: 1, reviewed: true, route, notes: addWorkforceNote(notes, review.reference) }); setReview(undefined); setAcknowledged(false); setPath("");
          setNotice("Reviewed note added for this run only.");
        } catch (error) { setNotice(error instanceof Error ? error.message : "Note could not be added."); }
      }}>Add reviewed note</button>
    </div>}
    {notes.length > 0 && <ul>{notes.map((note, index) => <li key={note.path}>{note.path} · {note.bytes} bytes · {note.sha256.slice(0, 12)}
      <button type="button" disabled={disabled} onClick={() => {
        const remaining = notes.filter((_, i) => i !== index);
        onChange(remaining.length && value ? { ...value, notes: remaining } : undefined);
      }}>Remove note</button></li>)}</ul>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
