import { requireAppliedMonitor, type AppliedMonitor } from "./workforce-applied-monitor";
import { trialComparisonRows, type TrialComparison } from "./workforce-trial-comparison";

type Direction = "improved" | "unchanged" | "worsened" | "unavailable";

/** Compare directions only. A controlled case and matched observations have different populations. */
export function trialMonitorAlignment(trial: TrialComparison, monitor: AppliedMonitor, proposalId: string, revision: string) {
  trialComparisonRows(trial, proposalId, trial.trial_id, revision);
  const verified = requireAppliedMonitor(monitor, revision);
  if (!verified || verified.status !== "observational" || !verified.matched ||
      verified.matched.status !== "matched" || !verified.matched.baseline || !verified.matched.candidate ||
      !verified.matched.deltas) return null;
  const matched = verified.matched;
  if (typeof matched.review_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(matched.review_sha256)) {
    throw new Error("Matched evidence is invalid.");
  }
  const checkDelta = (delta: number | null, before: number | null, after: number | null, available: boolean) => {
    if (!available ? delta !== null : delta === null || before === null || after === null ||
        Math.abs(delta - (after - before)) > 0.011) throw new Error("Matched evidence is inconsistent.");
  };
  checkDelta(matched.deltas!.owner_rating, matched.baseline!.average_user_rating, matched.candidate!.average_user_rating,
    matched.baseline!.rating_count >= 3 && matched.candidate!.rating_count >= 3);
  checkDelta(matched.deltas!.duration_seconds, matched.baseline!.average_duration_seconds, matched.candidate!.average_duration_seconds,
    matched.baseline!.duration_samples >= 3 && matched.candidate!.duration_samples >= 3);
  checkDelta(matched.deltas!.provider_tokens, matched.baseline!.average_provider_reported_tokens,
    matched.candidate!.average_provider_reported_tokens,
    matched.baseline!.provider_reported_token_samples >= 3 && matched.candidate!.provider_reported_token_samples >= 3);
  const direction = (delta: number | null, higherIsBetter: boolean): Direction =>
    delta === null ? "unavailable" : delta === 0 ? "unchanged" :
      (delta > 0) === higherIsBetter ? "improved" : "worsened";
  const fields = [
    { label: "Owner rating", trial: trial.candidate_minus_source.quality, observed: matched.deltas!.owner_rating,
      available: matched.baseline!.rating_count >= 3 && matched.candidate!.rating_count >= 3, higher: true },
    { label: "Duration", trial: trial.candidate_minus_source.duration_seconds, observed: matched.deltas!.duration_seconds,
      available: matched.baseline!.duration_samples >= 3 && matched.candidate!.duration_samples >= 3, higher: false },
    { label: "Reported tokens", trial: trial.candidate_minus_source.reported_tokens, observed: matched.deltas!.provider_tokens,
      available: matched.baseline!.provider_reported_token_samples >= 3 && matched.candidate!.provider_reported_token_samples >= 3, higher: false },
  ];
  return fields.map(field => {
    const controlled = direction(field.trial, field.higher);
    const observed = direction(field.available ? field.observed : null, field.higher);
    return { label: field.label, controlled, observed, relationship: controlled === "unavailable" || observed === "unavailable"
      ? "unavailable" : controlled === observed ? "same direction" : "different directions" };
  });
}
