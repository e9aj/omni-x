import { useState } from "react";
import type { AppliedMonitor, RestoredMonitor } from "./workforce-applied-monitor";
import { renderWorkforceMonitorReport } from "./workforce-monitor-report";
import { WorkforceMonitorDecision } from "./WorkforceMonitorDecision";
import { WorkforceTrialComparison } from "./WorkforceTrialComparison";
import { WorkforceComparisonCoverage } from "./WorkforceComparisonCoverage";

export function WorkforceAppliedMonitor({ monitor, proposalId }: { monitor: NonNullable<AppliedMonitor>; proposalId: string }) {
  const m = monitor.matched;
  const [preview, setPreview] = useState<{ at: string; text: string }>();
  const [notice, setNotice] = useState("");
  let current = false;
  if (preview) {
    try { current = renderWorkforceMonitorReport(proposalId, monitor, preview.at) === preview.text; } catch { /* Review changed. */ }
  }
  function prepare() {
    try {
      const at = new Date().toISOString();
      setPreview({ at, text: renderWorkforceMonitorReport(proposalId, monitor, at) });
      setNotice("Review the exact local report before downloading.");
    } catch { setPreview(undefined); setNotice("A verified matched comparison is required."); }
  }
  function download() {
    if (!preview || !current) { setNotice("The comparison changed. Preview the report again."); return; }
    let url: string | undefined;
    try {
      url = URL.createObjectURL(new Blob([preview.text], { type: "application/json;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url; link.download = `omnix-workforce-${proposalId}.json`; link.click();
      setNotice("Local report download requested.");
    } catch { setNotice("The local report could not be downloaded. The preview remains available."); }
    finally { if (url) { const objectUrl = url; window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000); } }
  }
  const show = (value: number | null, suffix = "") => value === null ? "unavailable" : `${value}${suffix}`;
  return <section aria-label="Matched applied revision monitoring">
    <h5>Matched applied revision monitoring</h5>
    {monitor.status === "unverifiable" || !m ? <p>The exact applied definition or saved baseline could not be verified. Reload the proposal and inspect its history.</p> : <>
      <p>Applied revision <code>{monitor.revision}</code>. Matching uses exact verified assignments, recorded provider/model, specialist tools and requested model. Unrecognised prompts, missing usage, external connections and mixed routes are excluded.</p>
      {monitor.revision && <WorkforceTrialComparison key={`${monitor.revision}:${m.review_sha256 ?? "unavailable"}`}
        proposalId={proposalId} appliedRevision={monitor.revision} monitor={monitor} />}
      {m.status === "unavailable" ? <p>The saved baseline changed or could not be verified.</p> :
        <p>{m.matched_per_side} matched task(s) per side · {m.baseline_excluded} baseline and {m.candidate_excluded} applied tasks excluded.</p>}
      {m.status === "insufficient" && <WorkforceComparisonCoverage matched={m} left="Baseline" right="Applied" />}
      {m.status === "matched" && m.baseline && m.candidate && m.deltas ? <>
        <p>Matched sample <code>{m.sample_sha256}</code></p>
        <table><thead><tr><th>Measure</th><th>Baseline</th><th>Applied</th><th>Change</th></tr></thead><tbody>
          <tr><th>Failed / settled</th><td>{m.baseline.failed_tasks}/{m.matched_per_side}</td><td>{m.candidate.failed_tasks}/{m.matched_per_side}</td><td>{show(m.deltas.failure_rate === null ? null : Math.round(m.deltas.failure_rate * 10000) / 100, " percentage points")}</td></tr>
          <tr><th>Owner rating</th><td>{show(m.baseline.average_user_rating)} ({m.baseline.rating_count})</td><td>{show(m.candidate.average_user_rating)} ({m.candidate.rating_count})</td><td>{show(m.deltas.owner_rating)}</td></tr>
          <tr><th>Duration</th><td>{show(m.baseline.average_duration_seconds, " s")}</td><td>{show(m.candidate.average_duration_seconds, " s")}</td><td>{show(m.deltas.duration_seconds, " s")}</td></tr>
          <tr><th>Provider tokens</th><td>{show(m.baseline.average_provider_reported_tokens)}</td><td>{show(m.candidate.average_provider_reported_tokens)}</td><td>{show(m.deltas.provider_tokens)}</td></tr>
        </tbody></table>
      </> : <p>At least three matched tasks per side are required for a comparison.</p>}
      <p className="muted">Matching does not establish equivalent outcomes or causation. These observations do not trigger a rollback or change permissions.</p>
      {m.status === "matched" && <>
        {monitor.revision && <WorkforceMonitorDecision key={`${proposalId}:${monitor.revision}`} proposalId={proposalId} revision={monitor.revision} />}
        <button type="button" onClick={prepare}>Preview metadata-only monitoring report</button>
        {preview && <section aria-label="Monitoring report preview">
          {!current && <p role="alert">The comparison changed. Prepare a new preview.</p>}
          <label>Exact local JSON report<textarea readOnly rows={12} value={preview.text} /></label>
          <button type="button" disabled={!current} onClick={download}>Download reviewed report</button>
          <button type="button" onClick={() => setPreview(undefined)}>Discard report preview</button>
        </section>}
        <p role="status">{notice}</p>
      </>}
    </>}
  </section>;
}

export function WorkforceRestoredMonitor({ monitor }: { monitor: RestoredMonitor }) {
  const m = monitor.matched;
  const show = (value: number | null, suffix = "") => value === null ? "unavailable" : `${value}${suffix}`;
  return <section aria-label="Matched rollback follow-up">
    <h5>Matched rollback follow-up</h5>
    {monitor.status !== "observational" || !m ? <p>The recorded rollback lineage could not be verified.</p> : <>
      <p>Restored revision <code>{monitor.restored_revision}</code>. Compared with applied revision <code>{monitor.applied_revision}</code>.</p>
      <p>{m.matched_per_side} matched task(s) per side · {m.baseline_excluded} applied and {m.candidate_excluded} restored tasks excluded.</p>
      {m.status === "insufficient" && <WorkforceComparisonCoverage matched={m} left="Applied" right="Restored" />}
      {m.status === "matched" && m.baseline && m.candidate && m.deltas ? <>
        <p>Matched sample <code>{m.sample_sha256}</code></p>
        <table><thead><tr><th>Measure</th><th>Applied</th><th>Restored</th><th>Change</th></tr></thead><tbody>
          <tr><th>Failed / settled</th><td>{m.baseline.failed_tasks}/{m.matched_per_side}</td><td>{m.candidate.failed_tasks}/{m.matched_per_side}</td><td>{show(m.deltas.failure_rate === null ? null : Math.round(m.deltas.failure_rate * 10000) / 100, " percentage points")}</td></tr>
          <tr><th>Owner rating</th><td>{show(m.baseline.average_user_rating)} ({m.baseline.rating_count})</td><td>{show(m.candidate.average_user_rating)} ({m.candidate.rating_count})</td><td>{show(m.deltas.owner_rating)}</td></tr>
          <tr><th>Duration</th><td>{show(m.baseline.average_duration_seconds, " s")}</td><td>{show(m.candidate.average_duration_seconds, " s")}</td><td>{show(m.deltas.duration_seconds, " s")}</td></tr>
          <tr><th>Provider tokens</th><td>{show(m.baseline.average_provider_reported_tokens)}</td><td>{show(m.candidate.average_provider_reported_tokens)}</td><td>{show(m.deltas.provider_tokens)}</td></tr>
        </tbody></table>
      </> : <p>At least three matched tasks per side are required.</p>}
      <p className="muted">Matches exact verified assignments, recorded provider/model, specialist tools and requested model. These observations do not establish equivalent outcomes or causation and do not trigger changes.</p>
    </>}
  </section>;
}
