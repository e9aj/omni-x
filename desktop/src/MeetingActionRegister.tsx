import { useState } from "react";
import { MeetingActionsBrainRestore } from "./MeetingActionsBrainRestore";
import { extractMeetingActionRegister, meetingActionTaskDraft, previewMeetingActionReconciliation, renderMeetingActionRegister,
  reviewedMeetingActions, validMeetingAction, type MeetingAction } from "./meeting-action-register";

export function MeetingActionRegister({ transcript, onTask, onStudio }: {
  transcript: string; onTask: (draft: string) => void; onStudio: (draft: string) => void;
}) {
  const [source, setSource] = useState("");
  const [items, setItems] = useState<MeetingAction[]>([]);
  const [omitted, setOmitted] = useState(0);
  const [notice, setNotice] = useState("");
  const [reconciliation, setReconciliation] = useState<{
    previous: string; current: string; result: ReturnType<typeof previewMeetingActionReconciliation>; edits: string;
  }>();
  const current = source === transcript;
  function extract() {
    if (source && !window.confirm("Replace the current action review and its edits with a fresh extraction?")) return;
    try {
      const result = extractMeetingActionRegister(transcript);
      setSource(transcript); setItems(result.items); setOmitted(result.omitted);
      setReconciliation(undefined);
      setNotice(result.items.length ? "Review each action and its source line. Nothing has been sent or saved." : "No supported explicitly labelled actions were found.");
    } catch { setNotice("The transcript exceeds the local review limit."); }
  }
  function previewReconciliation() {
    try {
      const result = previewMeetingActionReconciliation(items, source, transcript);
      setReconciliation({ previous: source, current: transcript, result, edits: JSON.stringify(items) });
      setNotice("Review the proposed carry-forward before applying it.");
    } catch { setReconciliation(undefined); setNotice("The transcript exceeds the local review limit."); }
  }
  function reconcile() {
    try {
      if (!reconciliation || reconciliation.previous !== source || reconciliation.current !== transcript ||
          reconciliation.edits !== JSON.stringify(items)) throw new Error("Stale review.");
      const result = previewMeetingActionReconciliation(items, source, transcript);
      if (JSON.stringify(result) !== JSON.stringify(reconciliation.result)) throw new Error("Stale review.");
      setSource(transcript); setItems(result.items); setOmitted(result.omitted); setReconciliation(undefined);
      setNotice(`Retained ${result.retained} reviewed actions. ${result.reset} previous reviews need checking again.`);
    } catch { setReconciliation(undefined); setNotice("The transcript or action review changed. Preview reconciliation again."); }
  }
  function edit(index: number, patch: Partial<MeetingAction>) {
    setItems((existing) => existing.map((item, position) => position === index ? { ...item, ...patch, reviewed: false } : item));
    setReconciliation(undefined);
    setNotice("Edited actions require another review.");
  }
  function restore(restored: MeetingAction[]): boolean {
    if (source && !window.confirm("Replace the current unsaved action review with the saved register? Existing Brain notes remain unchanged.")) return false;
    setSource(transcript); setItems(restored.map(item => ({ ...item, reviewed: false })));
    setOmitted(0); setReconciliation(undefined);
    setNotice("Saved actions restored. Compare each current source line and review every action again.");
    return true;
  }
  function task(item: MeetingAction) {
    try { reviewedMeetingActions([item], source, transcript); onTask(meetingActionTaskDraft(item)); }
    catch { setNotice("Review the current action before preparing a task draft."); }
  }
  function studio() {
    try { onStudio(renderMeetingActionRegister(reviewedMeetingActions(items, source, transcript))); }
    catch { setNotice("Review valid actions from the current transcript first."); }
  }
  const reviewed = items.filter((item) => item.reviewed);
  return <section className="candidate" aria-label="Local meeting action register">
    <h3>Review a local action register</h3>
    <p>Recognises explicit Action lines or bullets under Actions. Optional metadata uses “| Owner: name | Due: YYYY-MM-DD”. Missing details remain unspecified. No inference or provider request occurs.</p>
    <button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={extract}>{source ? "Start fresh action extraction" : "Extract structured actions locally"}</button>
    <MeetingActionsBrainRestore transcript={transcript} onRestore={restore} />
    {source && !current && <p role="alert">The transcript changed. Preview reconciliation to retain unambiguous unchanged reviews, or start fresh.
      {" "}<button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={previewReconciliation}>Preview action reconciliation</button></p>}
    {reconciliation && !current && reconciliation.previous === source && reconciliation.current === transcript &&
      reconciliation.edits === JSON.stringify(items) && <section className="candidate" aria-label="Action reconciliation preview">
        <h4>Action reconciliation preview</h4>
        <p>{reconciliation.result.retained} reviewed actions can carry forward. {reconciliation.result.reset} previous reviews require fresh checking. Repeated or omitted lines cannot carry reviews.</p>
        {reconciliation.result.discarded.length > 0 && <><p>These previous edits will be discarded:</p><ul>
          {reconciliation.result.discarded.map((item, index) => <li key={index}>Line {item.line} · {item.action} · owner {item.owner || "Unspecified"} · due {item.due || "Unspecified"}</li>)}
        </ul></>}
        <button type="button" onClick={reconcile}>Apply reviewed action reconciliation</button>
        {" "}<button type="button" onClick={() => setReconciliation(undefined)}>Keep previous action review</button>
      </section>}
    {omitted > 0 && <p role="alert">{omitted} actions exceeded the local limits and were omitted.</p>}
    {items.map((item, index) => <article className="candidate" key={item.line}>
      <h4>Action from line {item.line}</h4>
      <p>Source: <q>{item.source}</q></p>
      <label>Action<input maxLength={500} disabled={!current} value={item.action} onChange={(event) => edit(index, { action: event.target.value })} /></label>
      <label>Owner, if stated<input maxLength={100} disabled={!current} value={item.owner} onChange={(event) => edit(index, { owner: event.target.value })} /></label>
      <label>Due date, if stated<input maxLength={10} disabled={!current} placeholder="YYYY-MM-DD" value={item.due} onChange={(event) => edit(index, { due: event.target.value })} /></label>
      {!validMeetingAction(item) && <p role="alert">Enter a valid action and an optional real date in YYYY-MM-DD format.</p>}
      <label className="checkbox-row"><input type="checkbox" checked={item.reviewed} disabled={!current || !validMeetingAction(item)}
        onChange={(event) => setItems((existing) => existing.map((entry, position) => position === index ? { ...entry, reviewed: event.target.checked } : entry))} />
        I reviewed this action and its owner and date</label>
      <button type="button" disabled={!current || !item.reviewed || !validMeetingAction(item)} onClick={() => task(item)}>Prepare unsent task draft</button>
    </article>)}
    {items.length > 0 && <button type="button" disabled={!current || !reviewed.length || reviewed.some((item) => !validMeetingAction(item))} onClick={studio}>
      Stage reviewed actions in Studio
    </button>}
    <p role="status">{notice}</p>
  </section>;
}
