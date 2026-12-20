export type TrialComparison = {
  proposal_id: string; trial_id: string; snapshot_sha256: string; approval_review_sha256: string; comparison_sha256: string;
  applied_revision?: string;
  provenance: string;
  metrics: Record<"baseline" | "candidate", { quality: number; duration_seconds: number | null; reported_tokens: number | null }>;
  candidate_minus_source: { quality: number; duration_seconds: number | null; reported_tokens: number | null };
  token_breakdown?: Record<"baseline" | "candidate", { input: number; output: number } | null>;
};

const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
const measured = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v) && v >= 0;

export function trialTokenBreakdown(value: TrialComparison) {
  const split = value.token_breakdown;
  if (!split) return null;
  for (const side of ["baseline", "candidate"] as const) {
    const counts = split[side];
    if (counts === null && value.metrics[side].reported_tokens === null) continue;
    if (!counts || ![counts.input, counts.output].every(n => Number.isSafeInteger(n) && n >= 0) ||
        counts.input + counts.output !== value.metrics[side].reported_tokens) throw new Error("Invalid token breakdown");
  }
  return split;
}

export function trialComparisonRows(value: TrialComparison, proposal: string, trial: string, appliedRevision?: string) {
  if (!value || value.proposal_id !== proposal || value.trial_id !== trial ||
      !/^[0-9a-f-]{36}$/.test(value.trial_id) || appliedRevision && value.applied_revision !== appliedRevision ||
      !hash(value.snapshot_sha256) || !hash(value.approval_review_sha256) || !hash(value.comparison_sha256) ||
      value.provenance !== "one_controlled_case_owner_ratings_job_elapsed_provider_reported_usage") throw new Error("Invalid comparison");
  trialTokenBreakdown(value);
  const fields = [
    ["quality", "Owner quality rating", "/5", "Higher is better"],
    ["duration_seconds", "Elapsed job time", " s", "Lower is faster"],
    ["reported_tokens", "Provider-reported tokens", "", "Lower uses fewer tokens"],
  ] as const;
  return fields.map(([field, label, unit, direction]) => {
    const before = value.metrics?.baseline?.[field], after = value.metrics?.candidate?.[field];
    const delta = value.candidate_minus_source?.[field];
    if (field === "quality" && (![before, after].every(v => Number.isInteger(v) && v! >= 1 && v! <= 5))) throw new Error("Invalid rating");
    if (![before, after].every(v => v === null || measured(v)) ||
        field === "reported_tokens" && ![before, after].every(v => v === null || Number.isInteger(v)) ||
        (before === null || after === null ? delta !== null : !Number.isFinite(delta) || Math.abs(delta! - (after - before)) > 1e-8)) {
      throw new Error("Invalid measurement");
    }
    const display = (v: number | null) => v === null ? "Unavailable" : `${Number(v.toFixed(3))}${unit}`;
    return { field, label, direction, source: display(before), proposed: display(after),
      delta: delta === null ? "Unavailable" : `${delta > 0 ? "+" : ""}${display(delta)}` };
  });
}
