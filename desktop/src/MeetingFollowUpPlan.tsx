import { useState } from "react";
import { FOLLOW_UP_STATES, prepareMeetingFollowUpPlan, type FollowUpState, type FollowUpStatus } from "./meeting-follow-up-plan";
import type { MeetingAction } from "./meeting-action-register";
import { MeetingFollowUpFile } from "./MeetingFollowUpFile";

function localDate(): string {
  const date = new Date();
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
}
const LABELS: Record<FollowUpState, string> = { open: "Open", blocked: "Blocked", done: "Complete", unknown: "Unknown" };

export function MeetingFollowUpPlan({ items, source, transcript, onStudio }: {
  items: MeetingAction[]; source: string; transcript: string; onStudio: (draft: string) => void;
}) {
  const actionKey = JSON.stringify([items, source, transcript]);
  const [choices, setChoices] = useState<{ key: string; statuses: FollowUpStatus[] }>();
  const [asOf, setAsOf] = useState(localDate);
  const [preview, setPreview] = useState<{ key: string; text: string }>();
  const [confirmed, setConfirmed] = useState(false);
  const [notice, setNotice] = useState("");
  const selected = items.filter(item => item.reviewed);
  const statuses = choices?.key === actionKey ? choices.statuses : [];
  const signature = JSON.stringify([actionKey, statuses, asOf]);
  const fresh = !!source && source === transcript;
  const currentPreview = preview?.key === signature ? preview : undefined;
  function clear() { setPreview(undefined); setConfirmed(false); setNotice(""); }
  function choose(line: number, value: string) {
    clear();
    const next = statuses.filter(item => item.line !== line);
    if (FOLLOW_UP_STATES.includes(value as FollowUpState)) next.push({ line, state: value as FollowUpState });
    setChoices({ key: actionKey, statuses: next });
  }
  function prepare() {
    try {
      const text = prepareMeetingFollowUpPlan(items, source, transcript, statuses, asOf);
      setPreview({ key: signature, text }); setConfirmed(false); setNotice("Review the exact local follow-up plan.");
    } catch (error) { clear(); setNotice(error instanceof Error ? error.message : "The plan could not be prepared."); }
  }
  function stage() {
    if (!fresh || !currentPreview || !confirmed) return;
    try {
      const text = prepareMeetingFollowUpPlan(items, source, transcript, statuses, asOf);
      if (text !== currentPreview.text) throw new Error("The plan changed. Preview it again.");
      onStudio(text);
      setNotice("Studio staging requested. No tasks were created or sent.");
    } catch { clear(); setNotice("The plan changed. Preview it again."); }
  }
  return <details className="candidate">
    <summary>Prepare a local follow-up plan</summary>
    <p>Mark the current status of each reviewed action and choose a review date. The plan groups actions by due date and owner-reported status. Nothing is sent or scheduled.</p>
    <MeetingFollowUpFile items={items} source={source} transcript={transcript} statuses={statuses} asOf={asOf}
      onRestore={(restored, date) => { setChoices({ key: actionKey, statuses: restored }); setAsOf(date); clear(); setNotice("Follow-up choices restored. Preview the plan before staging."); }} />
    {!fresh && <p role="alert">The transcript changed. Review the current actions first.</p>}
    <fieldset disabled={!fresh || !selected.length}>
      <legend>Follow-up triage</legend>
      <label>Review date<input type="date" value={asOf} min="1900-01-01" onChange={event => { setAsOf(event.target.value); clear(); }} /></label>
      {selected.map(item => <label key={item.line}>Line {item.line} · {item.action}
        <select value={statuses.find(status => status.line === item.line)?.state ?? ""} onChange={event => choose(item.line, event.target.value)}>
          <option value="">Choose current status</option>
          {FOLLOW_UP_STATES.map(state => <option key={state} value={state}>{LABELS[state]}</option>)}
        </select>
      </label>)}
      <button type="button" disabled={statuses.length !== selected.length} onClick={prepare}>Preview follow-up plan</button>
      {currentPreview && <>
        <label>Exact unsent plan<textarea className="document-preview" readOnly rows={12} value={currentPreview.text} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed this plan and its status and date choices</label>
        <button type="button" disabled={!confirmed} onClick={stage}>Stage follow-up plan in Studio</button>
        <button type="button" onClick={clear}>Discard plan preview</button>
      </>}
    </fieldset>
    <p role="status">{notice}</p>
  </details>;
}
