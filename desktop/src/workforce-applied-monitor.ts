export type MonitorMetrics = { settled_tasks: number; failed_tasks: number; rating_count: number; average_user_rating: number | null;
  duration_samples: number; average_duration_seconds: number | null; provider_reported_token_samples: number; average_provider_reported_tokens: number | null };
export type AppliedMonitor = { status: "unverifiable" | "observational"; revision: string | null; source_revision: string | null;
  provenance: "exact_applied_definition_matched_observations_no_execution";
  matched: { status: "unavailable" | "insufficient" | "matched"; matched_per_side: number; baseline_excluded: number;
    candidate_excluded: number; baseline: MonitorMetrics | null; candidate: MonitorMetrics | null; sample_sha256: string | null; review_sha256?: string | null;
    deltas: { failure_rate: number | null; owner_rating: number | null; duration_seconds: number | null; provider_tokens: number | null } | null } | null };

export function requireAppliedMonitor(value: unknown, appliedRevision: string | null): AppliedMonitor | null {
  if (value === null && appliedRevision === null) return null;
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  const count = (v: unknown, max: number) => typeof v === "number" && Number.isSafeInteger(v) && v >= 0 && v <= max;
  const metric = (v: unknown, max: number) => v === null || typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= max;
  const signed = (v: unknown) => v === null || typeof v === "number" && Number.isFinite(v) && Math.abs(v) <= 1e12;
  const metrics = (m: MonitorMetrics | null, n: number) => !!m && m.settled_tasks === n && count(m.failed_tasks, n) &&
    count(m.rating_count, n) && metric(m.average_user_rating, 5) && count(m.duration_samples, n) &&
    metric(m.average_duration_seconds, 1e12) && count(m.provider_reported_token_samples, n) && metric(m.average_provider_reported_tokens, 1e12);
  if (!value || typeof value !== "object" || !hash(appliedRevision)) throw new Error("Applied monitor is invalid.");
  const review = value as AppliedMonitor;
  if (review.provenance !== "exact_applied_definition_matched_observations_no_execution") throw new Error("Applied monitor is invalid.");
  if (review.status === "unverifiable" && review.revision === null && review.source_revision === null && review.matched === null) return review;
  const m = review.matched;
  if (review.status !== "observational" || review.revision !== appliedRevision || !hash(review.source_revision) ||
      review.source_revision === review.revision || !m ||
      !["unavailable", "insufficient", "matched"].includes(m.status) || !count(m.matched_per_side, 100) ||
      !count(m.baseline_excluded, 500) || !count(m.candidate_excluded, 100)) throw new Error("Applied monitor is invalid.");
  if (m.status === "matched") {
    if (m.matched_per_side < 3 || !metrics(m.baseline, m.matched_per_side) || !metrics(m.candidate, m.matched_per_side) ||
        !hash(m.sample_sha256) || !m.deltas || !signed(m.deltas.failure_rate) || !signed(m.deltas.owner_rating) ||
        !signed(m.deltas.duration_seconds) || !signed(m.deltas.provider_tokens)) throw new Error("Applied monitor is invalid.");
  } else if (m.baseline !== null || m.candidate !== null || m.sample_sha256 !== null || m.deltas !== null ||
             (m.status === "insufficient" && m.matched_per_side >= 3)) throw new Error("Applied monitor is invalid.");
  return review;
}

export type RestoredMonitor = { status: "unverifiable" | "observational"; applied_revision: string | null;
  restored_revision: string | null; matched: AppliedMonitor["matched"];
  provenance: "exact_recorded_rollback_matched_observations_no_execution" };

export function requireRestoredMonitor(value: unknown, applied: AppliedMonitor | null): RestoredMonitor | null {
  if (value === null) return null;
  if (!value || typeof value !== "object" || !applied) throw new Error("Restored monitor is invalid.");
  const r = value as RestoredMonitor;
  if (r.provenance !== "exact_recorded_rollback_matched_observations_no_execution") throw new Error("Restored monitor is invalid.");
  if (r.status === "unverifiable" && r.applied_revision === null && r.restored_revision === null && r.matched === null) return r;
  if (r.status !== "observational" || applied.status !== "observational" || r.applied_revision !== applied.revision ||
      !r.restored_revision || !/^[a-f0-9]{64}$/.test(r.restored_revision) || r.restored_revision === r.applied_revision ||
      !r.matched || r.matched.baseline_excluded > 100 || r.matched.candidate_excluded > 100) throw new Error("Restored monitor is invalid.");
  requireAppliedMonitor({ status: "observational", revision: r.applied_revision, source_revision: r.restored_revision,
    provenance: "exact_applied_definition_matched_observations_no_execution", matched: r.matched }, r.applied_revision);
  return r;
}
