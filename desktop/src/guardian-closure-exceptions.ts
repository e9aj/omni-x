import type { SecurityAssessment, SecurityFinding } from "./security-types";
import type { SecurityClosureReview } from "./security-closure-review";

type Exception = { id: string; title: string; severity: SecurityFinding["severity"]; reason: "unresolved" | "risk_review_due"; due: string | null };
const SEVERITIES = ["critical", "high", "medium", "low", "informational"];
const STATES = ["open", "triaged", "remediation_approved", "fixed", "accepted"];

function validDate(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(value + "T00:00:00Z");
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

/** Compare the saved finding snapshot to the reviewed closure counts. */
export function guardianClosureExceptions(assessment: SecurityAssessment, review: SecurityClosureReview, worklist: unknown): Exception[] {
  if (!assessment || assessment.id !== review.assessment_id || assessment.updated !== review.updated ||
      assessment.state !== review.state || !validDate(review.as_of_utc) ||
      !Array.isArray(assessment.findings) || assessment.findings.length > 1000 ||
      assessment.findings.length !== review.total_findings || !worklist || typeof worklist !== "object") {
    throw new Error("The closure snapshot changed.");
  }
  const data = worklist as Record<string, unknown>;
  if (data.assessment_id !== assessment.id || data.as_of_utc !== review.as_of_utc ||
      data.provenance !== review.provenance || !Array.isArray(data.items) || !Array.isArray(data.accepted_reviews) ||
      data.items.length > 1000 || data.accepted_reviews.length > 1000) throw new Error("Invalid closure worklist.");
  const findings = new Map<string, SecurityFinding>();
  for (const finding of assessment.findings) {
    if (!finding || typeof finding.id !== "string" || !finding.id || findings.has(finding.id) ||
        finding.assessment_id !== assessment.id || typeof finding.title !== "string" ||
        !SEVERITIES.includes(finding.severity) || !STATES.includes(finding.state)) throw new Error("Invalid saved finding.");
    findings.set(finding.id, finding);
  }
  const seen = new Set<string>();
  const exceptions: Exception[] = [];
  let unresolved = 0, high = 0, dueReviews = 0, fixed = 0;
  for (const finding of findings.values()) if (finding.state === "fixed") fixed++;
  function take(raw: unknown): [Record<string, unknown>, SecurityFinding] {
    if (!raw || typeof raw !== "object") throw new Error("Invalid worklist item.");
    const item = raw as Record<string, unknown>;
    const finding = typeof item.finding_id === "string" ? findings.get(item.finding_id) : undefined;
    if (!finding || seen.has(finding.id) || item.severity !== finding.severity) throw new Error("Invalid worklist finding.");
    seen.add(finding.id);
    return [item, finding];
  }
  for (const raw of data.items) {
    const [item, finding] = take(raw);
    const due = finding.remediation?.due_date ?? null;
    if (finding.state === "fixed" || finding.state === "accepted" || item.state !== finding.state ||
        item.due_date !== due || (due !== null && !validDate(due))) throw new Error("Invalid unresolved finding.");
    unresolved++;
    if (finding.severity === "critical" || finding.severity === "high") high++;
    exceptions.push({ id: finding.id, title: finding.title, severity: finding.severity, reason: "unresolved", due });
  }
  for (const raw of data.accepted_reviews) {
    const [item, finding] = take(raw);
    const due = finding.risk_acceptance?.review_due_date ?? null;
    if (finding.state !== "accepted" || item.review_due_date !== due || (due !== null && !validDate(due))) {
      throw new Error("Invalid accepted risk.");
    }
    if (due === null || due <= review.as_of_utc) {
      dueReviews++;
      exceptions.push({ id: finding.id, title: finding.title, severity: finding.severity, reason: "risk_review_due", due });
    }
  }
  if (seen.size + fixed !== findings.size || unresolved !== review.unresolved_count ||
      high !== review.critical_or_high_unresolved_count || dueReviews !== review.accepted_reviews_due_count ||
      fixed !== review.fixed_count || data.unresolved_count !== unresolved ||
      data.critical_or_high_count !== high || data.accepted_reviews_due_count !== dueReviews) {
    throw new Error("Closure counts changed. Review again.");
  }
  return exceptions;
}
