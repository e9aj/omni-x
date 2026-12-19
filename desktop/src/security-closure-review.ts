export type SecurityClosureReview = {
  assessment_id: string;
  state: "draft" | "authorised" | "active" | "paused";
  updated: number;
  as_of_utc: string;
  snapshot_sha256: string;
  total_findings: number;
  unresolved_count: number;
  critical_or_high_unresolved_count: number;
  accepted_reviews_due_count: number;
  fixed_count: number;
  provenance: "saved_assessor_records_not_independently_verified";
};

export function parseSecurityClosureReview(value: unknown, id: string, state: string, updated: number): SecurityClosureReview {
  const envelope = value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
  const review = envelope?.review && typeof envelope.review === "object" && !Array.isArray(envelope.review)
    ? envelope.review as Record<string, unknown> : null;
  const expected = ["assessment_id", "state", "updated", "as_of_utc", "snapshot_sha256", "total_findings",
    "unresolved_count", "critical_or_high_unresolved_count", "accepted_reviews_due_count", "fixed_count", "provenance"];
  const count = (item: unknown): item is number => typeof item === "number" && Number.isSafeInteger(item) && item >= 0 && item <= 1000;
  if (!envelope || Object.keys(envelope).join("|") !== "review" || !review ||
      Object.keys(review).sort().join("|") !== expected.sort().join("|") ||
      review.assessment_id !== id || review.state !== state || review.updated !== updated ||
      typeof review.as_of_utc !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(review.as_of_utc) ||
      typeof review.snapshot_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(review.snapshot_sha256) ||
      !count(review.total_findings) || !count(review.unresolved_count) ||
      !count(review.critical_or_high_unresolved_count) || !count(review.accepted_reviews_due_count) ||
      !count(review.fixed_count) || review.unresolved_count + review.fixed_count > review.total_findings ||
      review.critical_or_high_unresolved_count > review.unresolved_count ||
      review.accepted_reviews_due_count > review.total_findings ||
      review.provenance !== "saved_assessor_records_not_independently_verified") {
    throw new Error("Guardian closure review response is invalid.");
  }
  return review as SecurityClosureReview;
}
