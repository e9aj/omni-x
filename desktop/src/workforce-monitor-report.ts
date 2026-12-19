import { requireAppliedMonitor, type AppliedMonitor, type MonitorMetrics } from "./workforce-applied-monitor";

/** Produce an allowlisted, local-only snapshot of a verified matched comparison. */
export function renderWorkforceMonitorReport(proposalId: string, monitor: NonNullable<AppliedMonitor>, capturedAt: string): string {
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(proposalId) ||
      !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(capturedAt) ||
      !Number.isFinite(Date.parse(capturedAt)) || new Date(capturedAt).toISOString() !== capturedAt) throw new Error("Invalid report identity.");
  const checked = requireAppliedMonitor(monitor, monitor.revision);
  const matched = checked?.matched;
  if (checked?.status !== "observational" || !checked.source_revision || !checked.revision ||
      matched?.status !== "matched" || !matched.baseline || !matched.candidate || !matched.deltas) {
    throw new Error("A verified matched comparison is required.");
  }
  const metrics = (m: MonitorMetrics) => ({
    settled_tasks: m.settled_tasks, failed_tasks: m.failed_tasks, rating_count: m.rating_count,
    average_user_rating: m.average_user_rating, duration_samples: m.duration_samples,
    average_duration_seconds: m.average_duration_seconds, provider_reported_token_samples: m.provider_reported_token_samples,
    average_provider_reported_tokens: m.average_provider_reported_tokens,
  });
  return JSON.stringify({
    format: "omnix-workforce-matched-monitor-v1", captured_at: capturedAt, proposal_id: proposalId,
    source_revision: checked.source_revision, applied_revision: checked.revision, sample_sha256: matched.sample_sha256,
    matched_per_side: matched.matched_per_side, baseline_excluded: matched.baseline_excluded,
    applied_excluded: matched.candidate_excluded, baseline: metrics(matched.baseline), applied: metrics(matched.candidate),
    change: { failure_rate: matched.deltas.failure_rate, owner_rating: matched.deltas.owner_rating,
      duration_seconds: matched.deltas.duration_seconds, provider_tokens: matched.deltas.provider_tokens },
    limitations: "Recorded provider/model and specialist scope matched. Missing usage, external connections and mixed routes excluded. Task difficulty remains uncontrolled. Observations do not establish causation or authorise rollback.",
  }, null, 2) + "\n";
}
