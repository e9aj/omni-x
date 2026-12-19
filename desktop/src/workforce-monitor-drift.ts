import { requireAppliedMonitor, type AppliedMonitor, type MonitorMetrics } from "./workforce-applied-monitor";

export type MonitorSnapshot = {
  proposal_id: string; workforce_id: string; revision: string; source_revision: string;
  snapshot_sha256: string; last_decision_id: number | null;
  matched: NonNullable<AppliedMonitor["matched"]>;
};

const hash = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const id = (value: unknown): value is string => typeof value === "string" && /^[0-9a-f-]{36}$/.test(value);

export function requireMonitorSnapshot(value: unknown, proposalId: string, revision: string): MonitorSnapshot {
  if (!value || typeof value !== "object") throw new Error("Monitoring snapshot is unavailable.");
  const s = value as MonitorSnapshot;
  if (s.proposal_id !== proposalId || !id(s.workforce_id) || s.revision !== revision || !hash(s.revision) ||
      !hash(s.source_revision) || s.source_revision === s.revision || !hash(s.snapshot_sha256) ||
      (s.last_decision_id !== null && (!Number.isSafeInteger(s.last_decision_id) || s.last_decision_id < 1)) ||
      !s.matched || s.matched.status !== "matched" || !hash(s.matched.review_sha256)) {
    throw new Error("Monitoring snapshot is invalid or belongs to another revision.");
  }
  requireAppliedMonitor({ status: "observational", revision, source_revision: s.source_revision, matched: s.matched,
    provenance: "exact_applied_definition_matched_observations_no_execution" }, revision);
  return s;
}

/** Compare exact observed samples. Equal aggregates can still hide changed individual observations. */
export function compareMonitorSnapshots(previous: unknown, current: unknown, proposalId: string, revision: string) {
  const before = requireMonitorSnapshot(previous, proposalId, revision);
  const after = requireMonitorSnapshot(current, proposalId, revision);
  if (before.workforce_id !== after.workforce_id || before.source_revision !== after.source_revision) {
    throw new Error("Monitoring lineage changed.");
  }
  const changes: Array<{ measure: string; before: number | null; after: number | null }> = [];
  const add = (measure: string, a: number | null, b: number | null) => {
    if (a !== b) changes.push({ measure, before: a, after: b });
  };
  const left = before.matched, right = after.matched;
  for (const key of ["matched_per_side", "baseline_excluded", "candidate_excluded"] as const) add(key, left[key], right[key]);
  const fields: Array<keyof MonitorMetrics> = ["settled_tasks", "failed_tasks", "rating_count", "average_user_rating",
    "duration_samples", "average_duration_seconds", "provider_reported_token_samples", "average_provider_reported_tokens"];
  for (const side of ["baseline", "candidate"] as const) {
    const a = left[side], b = right[side];
    if (!a || !b) throw new Error("Matched metrics are unavailable.");
    for (const field of fields) add(`${side}.${field}`, a[field], b[field]);
  }
  return { evidenceChanged: left.review_sha256 !== right.review_sha256,
    sampleChanged: left.sample_sha256 !== right.sample_sha256, changes };
}
