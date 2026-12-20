import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment, SecurityFinding } from "./security-types";
import { guardianCarryForwardMatches, prepareGuardianCarryForward, type CarryForwardDraft } from "./guardian-carry-forward";

export function GuardianCarryForward({ destination, assessments, disabled, onRecorded }: {
  destination: SecurityAssessment; assessments: SecurityAssessment[]; disabled: boolean; onRecorded: () => Promise<unknown>;
}) {
  const [sourceId, setSourceId] = useState("");
  const [findingId, setFindingId] = useState("");
  const [draft, setDraft] = useState<CarryForwardDraft | null>(null);
  const [review, setReview] = useState<ReturnType<typeof prepareGuardianCarryForward> | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const source = assessments.find((item) => item.id === sourceId && item.id !== destination.id);
  const finding = source?.findings.find((item) => item.id === findingId);
  const eligible = destination.state !== "closed" && destination.state !== "draft" && !!destination.authorization_expires && destination.authorization_expires > Date.now() / 1000;
  const current = !!(review && source && finding && draft && guardianCarryForwardMatches(review, destination, source, finding, draft));
  function reset() { setDraft(null); setReview(null); setAcknowledged(false); setNotice(""); }
  function update(patch: Partial<CarryForwardDraft>) {
    setDraft((value) => value ? { ...value, ...patch } : null); setReview(null); setAcknowledged(false); setNotice("");
  }
  function prepare() {
    if (disabled || busy || !source || !finding || !draft) return;
    try { setReview(prepareGuardianCarryForward(destination, source, finding, draft)); setAcknowledged(false); setNotice("Review the exact new finding before creating it."); }
    catch (error) { setReview(null); setNotice(error instanceof Error ? error.message : "Review unavailable."); }
  }
  async function save() {
    if (disabled || busy || !current || !review || !acknowledged || !source || !finding || !draft ||
        !guardianCarryForwardMatches(review, destination, source, finding, draft)) return;
    setBusy(true); setNotice("");
    try {
      const result: unknown = await invoke("backend_security_workspace", { action: "carry_forward_finding", assessmentId: destination.id,
        findingId: null, payload: { ...review, owner_acknowledged: true } });
      const saved = result as { finding?: { id?: string; assessment_id?: string; target?: string; state?: string } };
      if (!saved?.finding?.id || saved.finding.assessment_id !== destination.id || saved.finding.target !== finding.target || saved.finding.state !== "open") throw new Error("Unconfirmed result");
      reset(); setFindingId(""); setNotice("New open finding created locally. Previous decisions and approvals were not copied.");
      await onRecorded();
    } catch {
      setReview(null); setAcknowledged(false);
      setNotice("The outcome could not be confirmed. Refresh and inspect the destination findings before retrying.");
      try { await onRecorded(); } catch { /* Keep the outcome uncertain. */ }
    } finally { setBusy(false); }
  }
  if (assessments.length < 2) return null;
  return <details className="candidate">
    <summary>Carry a finding into this assessment</summary>
    <p className="muted">Create a new open finding from an earlier local record only when its exact target is in this assessment’s current authorised scope. Review and redact the text first. No test runs and no previous approval, fix or risk decision is copied.</p>
    {!eligible && <p role="status">A current authorised destination assessment is required.</p>}
    <fieldset disabled={disabled || busy || !eligible}><legend>Reviewed local carry-forward</legend>
      <label>Source assessment<select value={sourceId} onChange={(event) => { setSourceId(event.target.value); setFindingId(""); reset(); }}>
        <option value="">Choose a saved assessment</option>{assessments.filter((item) => item.id !== destination.id).map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select></label>
      {source && <label>Source finding<select value={findingId} onChange={(event) => {
        const id = event.target.value; setFindingId(id); reset();
        const selected = source.findings.find((item) => item.id === id);
        if (selected && destination.targets.includes(selected.target)) setDraft({ title: selected.title, severity: selected.severity, summary: selected.summary, recommendation: selected.recommendation });
      }}><option value="">Choose an in-scope finding</option>{source.findings.filter((item) => destination.targets.includes(item.target))
        .map((item) => <option key={item.id} value={item.id}>{item.title} · {item.target}</option>)}</select></label>}
      {finding && draft && <>
        <p>Original target: <code>{finding.target}</code> · original state: {finding.state.replaceAll("_", " ")}</p>
        <label>New finding title<input maxLength={160} value={draft.title} onChange={(event) => update({ title: event.target.value })} /></label>
        <label>Severity<select value={draft.severity} onChange={(event) => update({ severity: event.target.value as SecurityFinding["severity"] })}>
          {["critical", "high", "medium", "low", "informational"].map((value) => <option key={value}>{value}</option>)}
        </select></label>
        <label>Redacted summary<textarea maxLength={2000} value={draft.summary} onChange={(event) => update({ summary: event.target.value })} /></label>
        <label>Recommended action<textarea maxLength={2000} value={draft.recommendation} onChange={(event) => update({ recommendation: event.target.value })} /></label>
        <button type="button" onClick={prepare}>Preview new finding</button>
        {review && !current && <p role="alert">The source or destination changed. Prepare a new preview.</p>}
        {review && current && <section aria-label="Exact carry-forward preview">
          <h4>New open finding in {destination.title}</h4>
          <dl><dt>Target</dt><dd>{finding.target}</dd><dt>Source reference</dt><dd>Carry-forward {finding.id}</dd>
            <dt>Title and severity</dt><dd>{review.title} · {review.severity}</dd><dt>Summary</dt><dd>{review.summary}</dd>
            <dt>Recommended action</dt><dd>{review.recommendation}</dd></dl>
          <label><input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed this exact finding and its target for the destination scope.</label>
          <button type="button" disabled={!acknowledged} onClick={() => void save()}>Create reviewed open finding</button>
          <button type="button" onClick={() => { setReview(null); setAcknowledged(false); }}>Discard preview</button>
        </section>}
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
