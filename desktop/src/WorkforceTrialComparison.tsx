import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { trialComparisonRows, trialTokenBreakdown, type TrialComparison } from "./workforce-trial-comparison";
import { trialComparisonRequestKey, trialComparisonRequestIsCurrent } from "./workforce-trial-comparison-request";
import { trialMonitorAlignment } from "./workforce-trial-monitor-alignment";
import type { AppliedMonitor } from "./workforce-applied-monitor";

export function WorkforceTrialComparison({ proposalId, trialId, appliedRevision, monitor }: {
  proposalId: string; trialId?: string; appliedRevision?: string; monitor?: AppliedMonitor;
}) {
  const [loaded, setLoaded] = useState<{ key: string; value: TrialComparison }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const requestKey = trialComparisonRequestKey(proposalId, trialId, appliedRevision);
  const comparison = loaded?.key === requestKey ? loaded.value : undefined;
  const liveKey = useRef(requestKey);
  liveKey.current = requestKey;
  useEffect(() => {
    ++generation.current;
    setLoaded(undefined); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [proposalId, trialId, appliedRevision]);
  let alignment: ReturnType<typeof trialMonitorAlignment> = null;
  let alignmentError = false;
  if (comparison && monitor && appliedRevision) {
    try { alignment = trialMonitorAlignment(comparison, monitor, proposalId, appliedRevision); }
    catch { alignmentError = true; }
  }
  async function load() {
    if (busy) return;
    const ticket = ++generation.current;
    const key = requestKey;
    setBusy(true); setLoaded(undefined); setNotice("");
    try {
      const result = await invoke<TrialComparison>("backend_workforce_trial", { id: proposalId, body: { action: "comparison" } });
      if (!trialComparisonRequestIsCurrent(ticket, generation.current, key, liveKey.current)) return;
      trialComparisonRows(result, proposalId, trialId ?? result.trial_id, appliedRevision);
      setLoaded({ key, value: result });
    } catch {
      if (trialComparisonRequestIsCurrent(ticket, generation.current, key, liveKey.current)) {
        setNotice("The current rated evidence could not be verified. Refresh the trial before comparing.");
      }
    } finally {
      if (trialComparisonRequestIsCurrent(ticket, generation.current, key, liveKey.current)) setBusy(false);
    }
  }
  return <section aria-label="Controlled trial evidence comparison">
    <button type="button" disabled={busy} onClick={() => void load()}>{appliedRevision
      ? "Review original controlled trial" : "Compare recorded quality, time and tokens"}</button>
    {comparison && <>
      <table><thead><tr><th>Measure</th><th>Source</th><th>Proposed</th><th>Proposed − source</th></tr></thead>
        <tbody>{trialComparisonRows(comparison, proposalId, trialId ?? comparison.trial_id, appliedRevision).map(row => <tr key={row.field}>
          <th>{row.label}<br /><small>{row.direction}</small></th><td>{row.source}</td><td>{row.proposed}</td><td>{row.delta}</td>
        </tr>)}</tbody></table>
      {trialTokenBreakdown(comparison) && <table><thead><tr><th>Provider usage</th><th>Source</th><th>Proposed</th></tr></thead>
        <tbody>{(["input", "output"] as const).map(field => <tr key={field}><th>{field} tokens</th>
          <td>{comparison.token_breakdown?.baseline?.[field] ?? "Unavailable"}</td>
          <td>{comparison.token_breakdown?.candidate?.[field] ?? "Unavailable"}</td></tr>)}</tbody></table>}
      <p className="muted">One controlled test case and your recorded ratings. Elapsed time is measured for each job;
        token counts come from provider usage reports. These observations do not establish general improvement.
        Approval and application remain separate.</p>
      {appliedRevision && <p className="muted">This is the original controlled case for the verified applied revision.
        The matched monitoring table uses a different set of real tasks.</p>}
      {alignmentError && <p role="alert">The displayed monitoring evidence could not be verified. Reload the proposal.</p>}
      {alignment && <section aria-label="Controlled and observed direction comparison">
        <h6>Controlled case and matched observations</h6>
        <p>Matched sample <code>{monitor?.matched?.sample_sha256}</code>. Reload the proposal to refresh this sample.</p>
        <table><thead><tr><th>Measure</th><th>Controlled case</th><th>Matched observations</th><th>Comparison</th></tr></thead>
          <tbody>{alignment.map(row => <tr key={row.label}><th>{row.label}</th><td>{row.controlled}</td>
            <td>{row.observed}</td><td>{row.relationship}</td></tr>)}</tbody></table>
        <p className="muted">Directions use different samples and measures of quality. Agreement does not establish causation or authorise rollback.</p>
      </section>}
      <p>Evidence <code>{comparison.comparison_sha256}</code></p>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
