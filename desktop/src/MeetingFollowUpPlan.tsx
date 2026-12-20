import { useState } from "react";
import { FOLLOW_UP_STATES, prepareMeetingFollowUpPlan, previewFollowUpCarry, summariseFollowUpTriage, type FollowUpCarry, type FollowUpState, type FollowUpStatus } from "./meeting-follow-up-plan";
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
  const [choices, setChoices] = useState<{ key: string; items: MeetingAction[]; source: string; statuses: FollowUpStatus[] }>();
  const [carry, setCarry] = useState<{ key: string; candidates: FollowUpCarry[]; reset: number }>();
  const [approvedLines, setApprovedLines] = useState<number[]>([]);
  const [asOf, setAsOf] = useState(localDate);
  const [preview, setPreview] = useState<{ key: string; text: string }>();
  const [confirmed, setConfirmed] = useState(false);
  const [notice, setNotice] = useState("");
  const selected = items.filter(item => item.reviewed);
  const statuses = choices?.key === actionKey ? choices.statuses : [];
  const signature = JSON.stringify([actionKey, statuses, asOf]);
  const fresh = !!source && source === transcript;
  const currentPreview = preview?.key === signature ? preview : undefined;
  let triage: ReturnType<typeof summariseFollowUpTriage> | undefined;
  if (fresh) {
    try { triage = summariseFollowUpTriage(items, statuses, asOf); }
    catch { /* Invalid dates or choices cannot produce a summary. */ }
  }
  function clear() { setPreview(undefined); setConfirmed(false); setCarry(undefined); setApprovedLines([]); setNotice(""); }
  function saveChoices(next: FollowUpStatus[]) {
    setChoices({ key: actionKey, items: items.map(item => ({ ...item })), source, statuses: next });
  }
  function reviewCarry() {
    clear();
    if (!choices || !fresh) return;
    try {
      const result = previewFollowUpCarry(choices, items, source, transcript);
      setCarry({ key: JSON.stringify([actionKey, choices.key]), ...result });
      setNotice("Review matching actions before keeping any previous status choices.");
    } catch (error) { setNotice(error instanceof Error ? error.message : "Previous choices could not be compared."); }
  }
  function applyCarry() {
    if (!choices || !fresh || !carry || carry.key !== JSON.stringify([actionKey, choices.key]) || !approvedLines.length) return;
    try {
      const result = previewFollowUpCarry(choices, items, source, transcript);
      if (JSON.stringify(result) !== JSON.stringify({ candidates: carry.candidates, reset: carry.reset })) throw new Error();
      const next = result.candidates.filter(entry => approvedLines.includes(entry.line)).map(({ line, state }) => ({ line, state }));
      if (next.length !== approvedLines.length) throw new Error();
      saveChoices(next); clear(); setNotice("Selected status choices retained locally. Choose statuses for the remaining actions.");
    } catch { clear(); setNotice("The actions changed. Review previous choices again."); }
  }
  function choose(line: number, value: string) {
    clear();
    const next = statuses.filter(item => item.line !== line);
    if (FOLLOW_UP_STATES.includes(value as FollowUpState)) next.push({ line, state: value as FollowUpState });
    saveChoices(next);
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
      onRestore={(restored, date) => { saveChoices(restored); setAsOf(date); clear(); setNotice("Follow-up choices restored. Preview the plan before staging."); }} />
    {!fresh && <p role="alert">The transcript changed. Review the current actions first.</p>}
    {fresh && choices && choices.key !== actionKey && choices.statuses.length > 0 && <section className="candidate">
      <p>Previous status choices belong to an earlier action review. Compare them before selecting new statuses. Selecting a new status replaces the earlier choices.</p>
      <button type="button" onClick={reviewCarry}>Review previous status choices</button>
      {carry?.key === JSON.stringify([actionKey, choices.key]) && <>
        <p>{carry.reset} previous choice(s) could not be matched safely. Changed or repeated source lines and changed action details require a new status.</p>
        {carry.candidates.map(entry => <label className="checkbox-row" key={entry.line}>
          <input type="checkbox" checked={approvedLines.includes(entry.line)} onChange={event => {
            const checked = event.target.checked;
            setApprovedLines(previous => checked ? [...previous, entry.line] : previous.filter(line => line !== entry.line));
          }} />
          Keep {LABELS[entry.state]} for line {entry.line} (previously {entry.previousLine}) · {entry.action} · Owner {entry.owner || "Unspecified"} · Due {entry.due || "Unspecified"}
        </label>)}
        <button type="button" disabled={!approvedLines.length} onClick={applyCarry}>Apply selected status choices</button>
        <button type="button" onClick={clear}>Discard comparison</button>
      </>}
    </section>}
    <fieldset disabled={!fresh || !selected.length}>
      <legend>Follow-up triage</legend>
      <label>Review date<input type="date" value={asOf} min="1900-01-01" onChange={event => { setAsOf(event.target.value); clear(); }} /></label>
      {triage && <p role="status">Triage · {triage.counts.date_passed} due date passed · {triage.counts.today} due on review date · {triage.counts.upcoming} upcoming · {triage.counts.unscheduled} without a due date · {triage.counts.done} complete · {triage.untriaged} awaiting status. Counts use your status choices.</p>}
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
