import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireAppliedMonitor } from "./workforce-applied-monitor";
import { compareMonitorSnapshots, requireMonitorSnapshot, type MonitorSnapshot } from "./workforce-monitor-drift";
import { requireMonitorHistoryCursor } from "./workforce-monitor-history";
import { WorkforceRequestedRollback } from "./WorkforceRequestedRollback";

type Decision = "continue_observation" | "request_rollback_review";
const reasons = {
  continue_observation: ["insufficient_evidence", "acceptable_tradeoff"],
  request_rollback_review: ["quality_concern", "reliability_concern", "resource_concern"],
} as const;
type History = { id: number; created: number; decision: Decision; reason: string;
  snapshot: MonitorSnapshot };
type Review = { recorded: boolean; policy_changed: boolean; history: History[]; history_truncated: boolean;
  older_cursor: number | null; snapshot: MonitorSnapshot | null; rollback_review?: unknown };
const hash = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const validDecision = (value: unknown): value is Decision => value === "continue_observation" || value === "request_rollback_review";

function requireReview(value: unknown, id: string, revision: string, before?: number): Review {
  if (!value || typeof value !== "object") throw new Error("Monitoring review is unavailable.");
  const review = value as Review;
  const s = review.snapshot;
  if (review.policy_changed !== false || typeof review.recorded !== "boolean" || typeof review.history_truncated !== "boolean" ||
      !Array.isArray(review.history) || review.history.length > 20 ||
      !review.history.every((entry) => entry && Number.isSafeInteger(entry.id) && entry.id > 0 &&
        Number.isFinite(entry.created) && validDecision(entry.decision) &&
        (reasons[entry.decision] as readonly string[]).includes(entry.reason) && !!entry.snapshot &&
        hash(entry.snapshot.snapshot_sha256) && hash(entry.snapshot.revision) && !!entry.snapshot.matched &&
        hash(entry.snapshot.matched.review_sha256))) {
    throw new Error("Monitoring review is invalid or changed.");
  }
  for (const entry of review.history) requireMonitorSnapshot(entry.snapshot, id, revision);
  requireMonitorHistoryCursor(review.history, review.history_truncated, review.older_cursor, before);
  if (before !== undefined && s !== null) throw new Error("Historical monitoring pages cannot authorise a decision.");
  if (s === null && review.history.length > 0) return review;
  if (!s || s.proposal_id !== id || s.revision !== revision || !hash(s.snapshot_sha256) || !hash(s.source_revision) ||
      !s.matched || !hash(s.matched.review_sha256) || s.matched.status !== "matched") throw new Error("Monitoring evidence changed.");
  requireAppliedMonitor({ status: "observational", revision, source_revision: s.source_revision, matched: s.matched,
    provenance: "exact_applied_definition_matched_observations_no_execution" }, revision);
  requireMonitorSnapshot(s, id, revision);
  return review;
}

function MonitorDriftReview({ history, current, proposalId, revision }: {
  history: History[]; current: MonitorSnapshot; proposalId: string; revision: string;
}) {
  const [selected, setSelected] = useState(history[0]?.id ?? 0);
  const entry = history.find((item) => item.id === selected);
  if (!entry) return null;
  let comparison: ReturnType<typeof compareMonitorSnapshots>;
  try { comparison = compareMonitorSnapshots(entry.snapshot, current, proposalId, revision); }
  catch { return <p role="alert">The saved and current evidence cannot be compared for this revision.</p>; }
  const show = (value: number | null) => value === null ? "unavailable" : String(value);
  return <section aria-label="Compare monitoring decisions with current evidence">
    <h6>Compare with a saved disposition</h6>
    <label>Saved disposition<select value={selected} onChange={(event) => setSelected(Number(event.target.value))}>
      {history.map((item) => <option key={item.id} value={item.id}>
        {new Date(item.created * 1000).toLocaleString()} · {item.decision.replaceAll("_", " ")}
      </option>)}
    </select></label>
    <p>{comparison.evidenceChanged ? "Individual matched observations changed since this decision." : "The matched observation evidence is unchanged."}
      {comparison.sampleChanged ? " The matched task sequence changed." : " The matched task sequence is unchanged."}</p>
    {comparison.changes.length ? <table><thead><tr><th>Measure</th><th>At decision</th><th>Current</th></tr></thead>
      <tbody>{comparison.changes.map((item) => <tr key={item.measure}><th>{item.measure.replaceAll("_", " ")}</th>
        <td>{show(item.before)}</td><td>{show(item.after)}</td></tr>)}</tbody></table> :
      <p>Aggregate measures are unchanged. Individual corrections can still change the evidence.</p>}
    <p className="muted">This comparison uses saved observations for the same revision. Task difficulty remains uncontrolled. Review the current evidence before recording a new disposition.</p>
  </section>;
}

export function WorkforceMonitorDecision({ proposalId, revision }: { proposalId: string; revision: string }) {
  const [review, setReview] = useState<Review>();
  const [olderPage, setOlderPage] = useState<Review>();
  const [decision, setDecision] = useState<Decision>("continue_observation");
  const [reason, setReason] = useState<string>("insufficient_evidence");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  async function load() {
    setBusy(true); setConfirmed(false); setReview(undefined); setOlderPage(undefined); setNotice("");
    try {
      setReview(requireReview(await invoke("backend_workforce_monitor_decision", { id: proposalId }), proposalId, revision));
    } catch { setNotice("The exact applied revision or matched evidence is unavailable. Refresh the proposal before reviewing."); }
    finally { setBusy(false); }
  }
  async function loadOlder() {
    const before = (olderPage ?? review)?.older_cursor;
    if (busy || !before) return;
    setBusy(true); setConfirmed(false); setNotice("");
    try {
      const page = requireReview(await invoke("backend_workforce_monitor_decision", { id: proposalId, beforeId: before }), proposalId, revision, before);
      if (page.recorded || page.snapshot !== null) throw new Error();
      setOlderPage(page);
    } catch { setNotice("Older monitoring history could not be verified. Reload the current review before trying again."); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!review?.snapshot || !confirmed || busy || !(reasons[decision] as readonly string[]).includes(reason)) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<Review>("backend_workforce_monitor_decision", { id: proposalId, decision, reason,
        snapshotSha256: review.snapshot.snapshot_sha256, confirmed: true });
      if (!result.recorded || result.policy_changed !== false) throw new Error("Decision could not be confirmed.");
      setReview(undefined); setConfirmed(false);
      setNotice(decision === "request_rollback_review"
        ? "Rollback review requested. Reload the monitoring review to compare the saved versions. No configuration changed."
        : "Owner disposition recorded. No task, instruction or permission changed.");
    } catch {
      setReview(undefined); setConfirmed(false);
      setNotice("The evidence changed or the decision could not be recorded. Reload before reviewing again.");
    } finally { setBusy(false); }
  }
  return <section aria-label="Owner monitoring disposition">
    <h5>Owner monitoring disposition</h5>
    <p className="muted">Record a decision for the exact matched evidence. A rollback review request does not restore a revision.</p>
    <button type="button" disabled={busy} onClick={() => void load()}>{review ? "Refresh monitoring decision" : "Review current monitoring evidence"}</button>
    {review && <>
      {review.snapshot ? <>
        <p>Applied revision <code>{review.snapshot.revision}</code> · {review.snapshot.matched.matched_per_side} matched tasks per side</p>
        <p>Evidence snapshot <code>{review.snapshot.snapshot_sha256}</code></p>
        <details><summary>Inspect exact matched metrics</summary>
          <pre>{JSON.stringify(review.snapshot.matched, null, 2)}</pre>
        </details>
      </> : <p>Current evidence is unavailable for a new decision. Saved decisions remain available.</p>}
      {(olderPage ?? review).history.length > 0 && <p>{olderPage ? "Historical" : "Latest saved"} disposition · {(olderPage ?? review).history[0].decision.replaceAll("_", " ")} · {(olderPage ?? review).history[0].reason.replaceAll("_", " ")} · {new Date((olderPage ?? review).history[0].created * 1000).toLocaleString()}</p>}
      {(olderPage ?? review).history.length > 0 && <details><summary>Inspect recorded evidence</summary>
        <pre>{JSON.stringify((olderPage ?? review).history[0].snapshot, null, 2)}</pre>
      </details>}
      {(olderPage ?? review).history.length > 1 && <details><summary>Inspect this page of saved dispositions</summary>
        {(olderPage ?? review).history.map((entry) => <details key={entry.id}><summary>{new Date(entry.created * 1000).toLocaleString()} · {entry.decision.replaceAll("_", " ")}</summary>
          <pre>{JSON.stringify(entry.snapshot, null, 2)}</pre></details>)}
      </details>}
      {(olderPage ?? review).older_cursor && <button type="button" disabled={busy} onClick={() => void loadOlder()}>Load older dispositions</button>}
      {olderPage && <button type="button" disabled={busy} onClick={() => void load()}>Return to current monitoring review</button>}
      {review.snapshot && (olderPage ?? review).history.length > 0 && <MonitorDriftReview key={(olderPage ?? review).history[0].id} history={(olderPage ?? review).history} current={review.snapshot}
        proposalId={proposalId} revision={revision} />}
      {review.snapshot && !olderPage && <><label>Disposition<select value={decision} disabled={busy} onChange={(event) => {
        const next = event.target.value;
        if (!validDecision(next)) return;
        setDecision(next); setReason(reasons[next][0]); setConfirmed(false);
      }}><option value="continue_observation">Continue observation</option><option value="request_rollback_review">Request rollback review</option></select></label>
      <label>Reason<select value={reason} disabled={busy} onChange={(event) => { setReason(event.target.value); setConfirmed(false); }}>
        {reasons[decision].map((item) => <option key={item} value={item}>{item.replaceAll("_", " ")}</option>)}
      </select></label>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed this exact evidence and the limitations of the comparison.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void save()}>Record owner disposition</button></>}
      {review.snapshot && !olderPage && <WorkforceRequestedRollback value={review.rollback_review} proposalId={proposalId} revision={revision} />}
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setConfirmed(false); }}>Cancel review</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
