export type RequestedRollback = { proposal_id: string; workforce_id: string; source_revision: string; applied_revision: string;
  decision_id: number; decision_reason: string; matched_review_sha256: string; review_sha256: string };

export function parseRequestedRollback(value: unknown, proposalId: string, revision: string): RequestedRollback | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const r = value as RequestedRollback;
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  const keys = ["proposal_id", "workforce_id", "source_revision", "applied_revision", "decision_id", "decision_reason", "matched_review_sha256", "review_sha256"];
  if (Object.keys(r).length !== keys.length || !keys.every(key => Object.hasOwn(r, key)) ||
      r.proposal_id !== proposalId || r.applied_revision !== revision || !hash(revision) ||
      typeof r.workforce_id !== "string" || !/^[a-f0-9-]{36}$/.test(r.workforce_id) || !hash(r.source_revision) ||
      r.source_revision === revision || !hash(r.matched_review_sha256) || !hash(r.review_sha256) ||
      !Number.isSafeInteger(r.decision_id) || r.decision_id < 1 ||
      !["quality_concern", "reliability_concern", "resource_concern"].includes(r.decision_reason)) return undefined;
  return r;
}
