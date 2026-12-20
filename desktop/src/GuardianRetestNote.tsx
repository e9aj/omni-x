import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment, SecurityFinding } from "./security-types";
import { guardianRetestInsertion, guardianRetestNote, guardianRetestSnapshot, guardianRetestRecord, guardianRetestRecordReviewed, type RetestWorksheet } from "./guardian-retest-note";

export function GuardianRetestNote({ assessment, finding, disabled, onRecorded }: {
  assessment: SecurityAssessment; finding: SecurityFinding; disabled: boolean; onRecorded: () => Promise<unknown>;
}) {
  const [note, setNote] = useState(finding.remediation?.verification_current ? finding.remediation.verification_note : "");
  const [sheet, setSheet] = useState<RetestWorksheet>({ method: "", reference: "", observation: "", outcome: "" });
  const [preview, setPreview] = useState<{ snapshot: string; note: string; priorNote: string }>();
  const [confirmed, setConfirmed] = useState(false);
  const [recordPreview, setRecordPreview] = useState<{ snapshot: string; body: ReturnType<typeof guardianRetestRecord> }>();
  const [recordBusy, setRecordBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const snapshot = guardianRetestSnapshot(assessment, finding);
  function update(patch: Partial<RetestWorksheet>) {
    setSheet(old => ({ ...old, ...patch })); setPreview(undefined); setRecordPreview(undefined); setConfirmed(false); setNotice("");
  }
  function prepare() {
    try {
      if (!snapshot) throw new Error("The saved approved plan is unavailable.");
      setPreview({ snapshot, note: guardianRetestNote(sheet, assessment, finding), priorNote: note }); setConfirmed(false);
      setNotice("Review the exact proposed note before inserting it into the form.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  function insert() {
    if (disabled || !preview || !confirmed || note !== preview.priorNote) return;
    try {
      setNote(guardianRetestInsertion(preview.snapshot, assessment, finding, sheet, preview.note));
      setPreview(undefined); setConfirmed(false);
      setNotice("Note inserted into the form. Save the verification note separately, then review the fix.");
    } catch (error) { setPreview(undefined); setConfirmed(false); setNotice(String(error)); }
  }
  function prepareRecord() {
    try {
      if (!snapshot) throw new Error("The approved plan is unavailable.");
      setRecordPreview({ snapshot, body: guardianRetestRecord(sheet, assessment, finding) });
      setPreview(undefined); setConfirmed(false); setNotice("Review the exact observation before saving it locally.");
    } catch (error) { setRecordPreview(undefined); setNotice(String(error)); }
  }
  async function saveRecord() {
    if (disabled || recordBusy || !recordPreview || !confirmed) return;
    setRecordBusy(true);
    try {
      const payload = guardianRetestRecordReviewed(recordPreview.snapshot, assessment, finding, sheet, recordPreview.body);
      await invoke("backend_security_workspace", { action: "finding_retest", assessmentId: assessment.id, findingId: finding.id, payload });
      setRecordPreview(undefined); setConfirmed(false);
      setNotice("Observation saved locally. Previous verification is no longer current. A passing observation still requires a fresh verification note and separate fix review.");
      await onRecorded();
    } catch {
      setRecordPreview(undefined); setConfirmed(false);
      setNotice("Save could not be confirmed. Refresh the assessment before trying again.");
    } finally { setRecordBusy(false); }
  }
  return <>
    {finding.latest_retest && <p role="note">Last saved owner retest: {finding.latest_retest.outcome} · {finding.latest_retest.observation} · reference {finding.latest_retest.reference}. This is not independent verification.</p>}
    <label>User-attested verification note<textarea name="verification_note" aria-label="Verification note" maxLength={1000}
      value={note} onChange={event => { setNote(event.target.value); setPreview(undefined); setConfirmed(false); }} /></label>
    {snapshot && <details className="candidate">
      <summary>Prepare a local retest note</summary>
      <p>Target <code>{finding.target}</code> · saved remediation revision {finding.remediation?.updated}</p>
      <p className="muted">Record your own authorised retest observations. OMNI-X does not run a test or verify the outcome. Avoid credentials, personal details and raw logs.</p>
      <fieldset disabled={disabled || recordBusy}><legend>Retest worksheet</legend>
        <label>Method and scope checked<input maxLength={180} value={sheet.method} onChange={event => update({ method: event.target.value })} /></label>
        <label>Local evidence or ticket reference<input maxLength={100} value={sheet.reference} onChange={event => update({ reference: event.target.value })} /></label>
        <label>Observed result<textarea maxLength={400} value={sheet.observation} onChange={event => update({ observation: event.target.value })} /></label>
        <label>Owner-observed outcome<select value={sheet.outcome} onChange={event => update({ outcome: event.target.value as RetestWorksheet["outcome"] })}>
          <option value="">Choose outcome</option><option value="pass">Pass</option><option value="fail">Fail</option><option value="inconclusive">Inconclusive</option>
        </select></label>
        {sheet.outcome && <p role="note">Saving any observation invalidates earlier verification. The finding remains approved for remediation. A pass still requires a fresh verification note and separate fix review.</p>}
        {(sheet.outcome === "fail" || sheet.outcome === "inconclusive") && !!note && <button type="button" onClick={() => {
          setNote(""); setPreview(undefined); setConfirmed(false); setNotice("Note cleared in the form. Save separately to persist this change.");
        }}>Clear verification note in form</button>}
        <button type="button" disabled={!snapshot || sheet.outcome !== "pass"} onClick={prepare}>Preview passing note</button>
        {sheet.outcome && <button type="button" onClick={prepareRecord}>Preview local observation</button>}
        {recordPreview && <section aria-label="Exact local observation preview">
          <p>Finding {finding.id} · plan revision {recordPreview.body.expected_plan_updated} · {recordPreview.body.outcome}</p>
          <p>Method: {recordPreview.body.method}</p><p>Reference: {recordPreview.body.reference}</p><p>Observation: {recordPreview.body.observation}</p>
          <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed this exact owner-attested observation for the saved plan.</label>
          <button type="button" disabled={!confirmed || disabled || recordBusy || snapshot !== recordPreview.snapshot} onClick={() => void saveRecord()}>Save observation locally</button>
          <button type="button" onClick={() => { setRecordPreview(undefined); setConfirmed(false); }}>Cancel observation</button>
        </section>}
        {preview && <section aria-label="Exact retest note preview">
          <p>Existing form note: {preview.priorNote || "Empty"}</p><p>Proposed note: {preview.note}</p>
          <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed this exact owner-attested note for the saved plan and target.</label>
          <button type="button" disabled={!confirmed || snapshot !== preview.snapshot || note !== preview.priorNote} onClick={insert}>Insert reviewed note into form</button>
          <button type="button" onClick={() => { setPreview(undefined); setConfirmed(false); }}>Cancel preview</button>
        </section>}
      </fieldset>
      {notice && <p role="status">{notice}</p>}
    </details>}
  </>;
}
