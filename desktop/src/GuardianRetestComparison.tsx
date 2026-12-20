import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { FindingHistoryPage } from "./guardian-finding-history";
import { compareRetests, retestChoices, type RetestComparison } from "./guardian-retest-comparison";
import { guardianRetestFollowup } from "./guardian-retest-followup";
import type { SecurityAssessment } from "./security-types";

export default function GuardianRetestComparison({ assessment, findingId, updated, events, disabled, onStage }: {
  assessment: SecurityAssessment; findingId: string; updated: number; events: FindingHistoryPage["events"]; disabled: boolean;
  onStage: (text: string) => boolean;
}) {
  const assessmentId = assessment.id;
  const choices = retestChoices(events);
  const [baseline, setBaseline] = useState("");
  const [current, setCurrent] = useState("");
  const [result, setResult] = useState<RetestComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [draft, setDraft] = useState<ReturnType<typeof guardianRetestFollowup>>();
  const generation = useRef(0);
  const live = useRef({ assessment, disabled, baseline, current });
  live.current = { assessment, disabled, baseline, current };
  useEffect(() => {
    ++generation.current; setResult(undefined); setDraft(undefined); setBusy(false); setNotice(""); setBaseline(""); setCurrent("");
    return () => { ++generation.current; };
  }, [assessmentId, assessment.updated, findingId, updated, disabled]);

  function select(setter: (value: string) => void, value: string) {
    ++generation.current; setBusy(false); setResult(undefined); setDraft(undefined); setNotice(""); setter(value);
  }
  async function compare() {
    const first = choices.find((event) => String(event.id) === baseline);
    const second = choices.find((event) => String(event.id) === current);
    if (disabled || busy || !first || !second || first.id >= second.id) return;
    const ticket = ++generation.current;
    setBusy(true); setResult(undefined); setDraft(undefined); setNotice("");
    try {
      const read = (eventId: number) => invoke<unknown>("backend_security_workspace", {
        action: "finding_retest_inspection", assessmentId, findingId,
        payload: { expected_updated: updated, event_id: eventId },
      });
      const [a, b] = await Promise.all([read(first.id), read(second.id)]);
      const comparison = compareRetests(a, b, { assessmentId, findingId, updated }, first, second);
      if (ticket === generation.current) setResult(comparison);
    } catch {
      if (ticket === generation.current) setNotice("The saved retests could not be safely compared. Refresh the finding history.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  async function prepareFollowup(stage: boolean) {
    const first = choices.find(event => String(event.id) === baseline);
    const second = choices.find(event => String(event.id) === current);
    if (disabled || busy || !result || !first || !second || (stage && !draft)) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("");
    try {
      const read = (eventId: number) => invoke<unknown>("backend_security_workspace", {
        action: "finding_retest_inspection", assessmentId, findingId,
        payload: { expected_updated: updated, event_id: eventId },
      });
      const [a, b, response] = await Promise.all([read(first.id), read(second.id),
        invoke<{ assessment: SecurityAssessment }>("backend_security_workspace", {
          action: "get", assessmentId, findingId: null, payload: null,
        })]);
      const saved = response.assessment;
      const state = live.current;
      if (ticket !== generation.current || state.disabled || state.assessment.id !== assessmentId ||
          state.assessment.updated !== assessment.updated || state.baseline !== baseline || state.current !== current) return;
      if (!saved || saved.id !== assessmentId || saved.updated !== assessment.updated) throw new Error("stale");
      const fresh = guardianRetestFollowup(saved, findingId, compareRetests(a, b, { assessmentId, findingId, updated }, first, second));
      const expected = guardianRetestFollowup(assessment, findingId, result);
      if (fresh.revision !== expected.revision || fresh.text !== expected.text ||
          (stage && (!draft || draft.revision !== fresh.revision || draft.text !== fresh.text))) throw new Error("stale");
      if (stage) {
        if (onStage(fresh.text)) { setDraft(undefined); setNotice("Draft opened in Task Queue. Nothing was queued or executed."); }
      } else { setDraft(fresh); setNotice("Review the exact local draft before opening it in Task Queue."); }
    } catch {
      if (ticket === generation.current) { setDraft(undefined); setNotice("The saved retests or authorisation changed. Compare them again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  if (choices.length < 2) return null;
  return <details className="candidate">
    <summary>Compare saved retests</summary>
    <p>Choose two loaded owner observations in chronological order. Their outcomes remain unverified.</p>
    {([["Baseline retest", baseline, setBaseline], ["Later retest", current, setCurrent]] as const).map(([label, value, setter]) =>
      <label key={label}>{label}<select value={value} disabled={disabled || busy}
        onChange={(event) => select(setter, event.target.value)}>
        <option value="">Choose a retest</option>
        {[...choices].reverse().map((event) => <option key={event.id} value={event.id}>
          {new Date(event.created * 1000).toLocaleString()} · {event.outcome} · #{event.id}
        </option>)}
      </select></label>)}
    <button type="button" disabled={disabled || busy || !baseline || !current || Number(baseline) >= Number(current)}
      onClick={() => void compare()}>Compare selected observations</button>
    {result && <section aria-label="Retest comparison">
      <p>Plan revision {result.samePlan ? "unchanged" : "changed"} · method {result.sameMethod ? "unchanged" : "changed"} · reference {result.sameReference ? "unchanged" : "changed"}</p>
      <div className="comparison-grid">{([["Baseline", result.baseline], ["Later", result.current]] as const).map(([label, item]) =>
        <div key={label}><h4>{label} · {item.outcome}</h4>
          <p>Plan revision {item.expected_plan_updated}</p><p>Method: {item.method}</p>
          <p>Reference: {item.reference}</p><p className="preserve-lines">Observation: {item.observation}</p></div>)}</div>
      <p className="muted">Historical owner statements. This comparison does not verify remediation or change the finding.</p>
      <button type="button" disabled={disabled || busy} onClick={() => void prepareFollowup(false)}>Preview local follow-up draft</button>
      {draft && <><label>Exact Task Queue draft<textarea readOnly className="document-preview" rows={8} value={draft.text} /></label>
        <button type="button" disabled={disabled || busy} onClick={() => void prepareFollowup(true)}>Open reviewed draft in Task Queue</button>
        <button type="button" disabled={busy} onClick={() => setDraft(undefined)}>Discard draft</button></>}
      <button type="button" disabled={busy} onClick={() => { setResult(undefined); setDraft(undefined); }}>Hide comparison</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
