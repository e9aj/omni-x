import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment, SecurityFinding } from "./security-types";
import { canCorrectFinding, findingCorrectionMatches, prepareFindingCorrection, type FindingCorrectionDraft } from "./guardian-finding-correction";

export default function GuardianFindingCorrection({ assessment, finding, disabled, onRecorded }: {
  assessment: SecurityAssessment; finding: SecurityFinding; disabled: boolean; onRecorded: () => Promise<unknown>;
}) {
  const [draft, setDraft] = useState<FindingCorrectionDraft>({ title: finding.title, severity: finding.severity,
    summary: finding.summary, recommendation: finding.recommendation });
  const [review, setReview] = useState<ReturnType<typeof prepareFindingCorrection> | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  if (!canCorrectFinding(assessment, finding)) return null;
  const current = !!review && findingCorrectionMatches(review, assessment, finding, draft);
  function update(patch: Partial<FindingCorrectionDraft>) {
    setDraft((prior) => ({ ...prior, ...patch })); setReview(null); setAcknowledged(false); setNotice("");
  }
  function preview() {
    try { setReview(prepareFindingCorrection(assessment, finding, draft)); setAcknowledged(false); setNotice(""); }
    catch (error) { setReview(null); setAcknowledged(false); setNotice(error instanceof Error ? error.message : "Preview unavailable."); }
  }
  async function save() {
    if (disabled || busy || !review || !acknowledged || !findingCorrectionMatches(review, assessment, finding, draft)) return;
    setBusy(true); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", { action: "finding_correction",
        assessmentId: assessment.id, findingId: finding.id, payload: { ...review, owner_acknowledged: true } });
      const saved = raw as { finding?: SecurityFinding };
      if (!saved?.finding || saved.finding.id !== finding.id || saved.finding.assessment_id !== assessment.id ||
          saved.finding.state !== "open" || saved.finding.title !== review.title || saved.finding.severity !== review.severity ||
          saved.finding.summary !== review.summary || saved.finding.recommendation !== review.recommendation) throw new Error("Unconfirmed");
      setReview(null); setAcknowledged(false); setNotice("Correction saved. Review the open finding before triaging it again.");
      await onRecorded();
    } catch {
      setReview(null); setAcknowledged(false);
      setNotice("The outcome could not be confirmed. Refresh the assessment before trying again.");
      try { await onRecorded(); } catch { /* Keep the outcome uncertain. */ }
    } finally { setBusy(false); }
  }
  return <details className="candidate"><summary>Correct manually recorded finding</summary>
    <p className="muted">Review local metadata only. The target and source stay unchanged. A correction returns the finding to open for fresh triage. Earlier metadata remains in the local audit record. Findings with later decisions cannot be corrected here.</p>
    <fieldset disabled={disabled || busy}><legend>Correction draft</legend>
      <label>Title<input maxLength={160} value={draft.title} onChange={(event) => update({ title: event.target.value })} /></label>
      <label>Severity<select value={draft.severity} onChange={(event) => update({ severity: event.target.value as SecurityFinding["severity"] })}>
        {["critical", "high", "medium", "low", "informational"].map((value) => <option key={value}>{value}</option>)}
      </select></label>
      <label>Redacted summary<textarea maxLength={2000} value={draft.summary} onChange={(event) => update({ summary: event.target.value })} /></label>
      <label>Recommended action<textarea maxLength={2000} value={draft.recommendation} onChange={(event) => update({ recommendation: event.target.value })} /></label>
      <button type="button" onClick={preview}>Preview correction</button>
      {review && !current && <p role="alert">The finding or assessment changed. Prepare a new preview.</p>}
      {review && current && <section aria-label="Exact correction preview"><h4>Review corrected finding</h4>
        <dl><dt>Target and source</dt><dd>{finding.target} · {finding.source}</dd>
          <dt>Title and severity</dt><dd>{review.title} · {review.severity}</dd><dt>Summary</dt><dd>{review.summary}</dd>
          <dt>Recommended action</dt><dd>{review.recommendation}</dd></dl>
        <label><input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed this exact correction and its unchanged scope.</label>
        <button type="button" disabled={!acknowledged} onClick={() => void save()}>Save reviewed correction</button>
        <button type="button" onClick={() => { setReview(null); setAcknowledged(false); }}>Discard preview</button>
      </section>}
    </fieldset>{notice && <p role="status">{notice}</p>}
  </details>;
}
