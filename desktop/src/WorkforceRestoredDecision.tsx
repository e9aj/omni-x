import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireMonitorSnapshot, type MonitorSnapshot } from "./workforce-monitor-drift";
import { requireMonitorHistoryCursor } from "./workforce-monitor-history";

const reasons = {
  continue_observation: ["monitor_more", "acceptable_tradeoff"],
  close_followup: ["acceptable_outcome"],
  request_fresh_review: ["quality_concern", "reliability_concern", "resource_concern"],
} as const;
type Decision = keyof typeof reasons;
type Entry = { id: number; created: number; decision: Decision; reason: string; snapshot: MonitorSnapshot };
type Review = { recorded: boolean; policy_changed: boolean; snapshot: MonitorSnapshot | null;
  history: Entry[]; history_truncated: boolean; older_cursor: number | null };

export function requireRestoredDecision(value: unknown, proposal: string, applied: string, restored: string, before?: number): Review {
  if (!value || typeof value !== "object") throw new Error("Rollback review unavailable.");
  const r = value as Review;
  const check = (s: unknown) => {
    const snapshot = requireMonitorSnapshot(s, proposal, restored);
    if (snapshot.source_revision !== applied || snapshot.matched.baseline_excluded > 100) throw new Error("Rollback lineage changed.");
    return snapshot;
  };
  if (r.policy_changed !== false || typeof r.recorded !== "boolean" || !Array.isArray(r.history) ||
      r.history.some(e => !e || !Number.isFinite(e.created) || e.created <= 0 ||
        !Object.hasOwn(reasons, e.decision) || !(reasons[e.decision] as readonly string[]).includes(e.reason))) throw new Error("Invalid rollback review.");
  requireMonitorHistoryCursor(r.history, r.history_truncated, r.older_cursor, before);
  r.history.forEach(e => check(e.snapshot));
  if (r.snapshot !== null) check(r.snapshot);
  if (before !== undefined && (r.snapshot !== null || r.recorded)) throw new Error("Historical review cannot authorise changes.");
  return r;
}

export function WorkforceRestoredDecision({ proposalId, applied, restored }: {
  proposalId: string; applied: string; restored: string;
}) {
  const [review, setReview] = useState<Review>();
  const [page, setPage] = useState<Review>();
  const [decision, setDecision] = useState<Decision>("continue_observation");
  const [reason, setReason] = useState<string>("monitor_more");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function load(before?: number) {
    if (busy) return;
    setBusy(true); setConfirmed(false); setNotice("");
    try {
      const r = requireRestoredDecision(await invoke("backend_workforce_restored_decision", {
        id: proposalId, beforeId: before ?? null,
      }), proposalId, applied, restored, before);
      if (r.recorded) throw new Error();
      if (before === undefined) { setReview(r); setPage(undefined); } else setPage(r);
    } catch { setReview(undefined); setPage(undefined); setNotice("Rollback evidence is unavailable or changed. Refresh before reviewing."); }
    finally { setBusy(false); }
  }
  async function save() {
    if (busy || !confirmed || !review?.snapshot || page || !(reasons[decision] as readonly string[]).includes(reason)) return;
    setBusy(true); setNotice("");
    try {
      const r = requireRestoredDecision(await invoke("backend_workforce_restored_decision", {
        id: proposalId, decision, reason, snapshotSha256: review.snapshot.snapshot_sha256, confirmed: true,
      }), proposalId, applied, restored);
      if (!r.recorded) throw new Error();
      setReview(undefined); setNotice("Disposition recorded. Refresh to inspect the latest history. No configuration changed.");
    } catch { setReview(undefined); setNotice("Decision was not confirmed. Refresh the saved history before retrying."); }
    finally { setConfirmed(false); setBusy(false); }
  }
  const shown = page ?? review;
  return <section aria-label="Post-rollback owner review">
    <h5>Post-rollback owner review</h5>
    <p className="muted">Record a disposition for the exact matched observations. Results are observational and do not establish causation. No decision changes a team, permissions or execution.</p>
    <button type="button" disabled={busy} onClick={() => void load()}>Review current rollback evidence</button>
    {review && !page && (review.snapshot ? <fieldset disabled={busy}>
      <legend>Current matched evidence</legend>
      <p>Applied <code>{applied}</code> · restored <code>{restored}</code></p>
      <details><summary>Inspect exact evidence and metrics</summary><pre>{JSON.stringify(review.snapshot, null, 2)}</pre></details>
      <label>Disposition<select value={decision} onChange={e => {
        const next = e.target.value as Decision; setDecision(next); setReason(reasons[next][0]); setConfirmed(false);
      }}>{Object.keys(reasons).map(key => <option key={key} value={key}>{key.replaceAll("_", " ")}</option>)}</select></label>
      <label>Reason<select value={reason} onChange={e => { setReason(e.target.value); setConfirmed(false); }}>
        {reasons[decision].map(item => <option key={item} value={item}>{item.replaceAll("_", " ")}</option>)}</select></label>
      <label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> I reviewed this exact evidence.</label>
      <button type="button" disabled={!confirmed} onClick={() => void save()}>Record owner disposition</button>
    </fieldset> : <p>Current restored revision or sufficient matched evidence is unavailable. Saved history remains available.</p>)}
    {shown && <div><h6>{page ? "Earlier dispositions" : "Recent dispositions"}</h6>
      {shown.history.length ? <ol>{shown.history.map(e => <li key={e.id}>{new Date(e.created * 1000).toLocaleString()} ·
        {" "}{e.decision.replaceAll("_", " ")} · {e.reason.replaceAll("_", " ")}
        <details><summary>Recorded evidence</summary><pre>{JSON.stringify(e.snapshot, null, 2)}</pre></details></li>)}</ol> : <p>No saved dispositions.</p>}
      {shown.older_cursor !== null && <button type="button" disabled={busy} onClick={() => void load(shown.older_cursor!)}>Load earlier dispositions</button>}
      {page && <button type="button" disabled={busy} onClick={() => void load()}>Return to current review</button>}
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
