import { useState } from "react";
import { extractMeetingActionRegister, meetingActionTaskDraft, renderMeetingActionRegister,
  reviewedMeetingActions, validMeetingAction, type MeetingAction } from "./meeting-action-register";

export function MeetingActionRegister({ transcript, onTask, onStudio }: {
  transcript: string; onTask: (draft: string) => void; onStudio: (draft: string) => void;
}) {
  const [source, setSource] = useState("");
  const [items, setItems] = useState<MeetingAction[]>([]);
  const [omitted, setOmitted] = useState(0);
  const [notice, setNotice] = useState("");
  const current = source === transcript;
  function extract() {
    try {
      const result = extractMeetingActionRegister(transcript);
      setSource(transcript); setItems(result.items); setOmitted(result.omitted);
      setNotice(result.items.length ? "Review each action and its source line. Nothing has been sent or saved." : "No supported explicitly labelled actions were found.");
    } catch { setNotice("The transcript exceeds the local review limit."); }
  }
  function edit(index: number, patch: Partial<MeetingAction>) {
    setItems((existing) => existing.map((item, position) => position === index ? { ...item, ...patch, reviewed: false } : item));
    setNotice("Edited actions require another review.");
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
    <button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={extract}>Extract structured actions locally</button>
    {source && !current && <p role="alert">The transcript changed. Extract actions again before using these drafts.</p>}
    {omitted > 0 && <p role="alert">{omitted} actions exceeded the local limits and were omitted.</p>}
    {items.map((item, index) => <article className="candidate" key={item.line}>
      <h4>Action from line {item.line}</h4>
      <p>Source: <q>{item.source}</q></p>
      <label>Action<input maxLength={500} value={item.action} onChange={(event) => edit(index, { action: event.target.value })} /></label>
      <label>Owner, if stated<input maxLength={100} value={item.owner} onChange={(event) => edit(index, { owner: event.target.value })} /></label>
      <label>Due date, if stated<input maxLength={10} placeholder="YYYY-MM-DD" value={item.due} onChange={(event) => edit(index, { due: event.target.value })} /></label>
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
