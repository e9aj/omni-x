type WorklistRow = {
  finding_id: string;
  severity: string;
  state?: string;
  due_date?: string | null;
  review_due_date?: string | null;
  timing: string;
};

export type ReviewedSecurityWorklist = {
  assessment_id: string;
  as_of_utc: string;
  provenance: string;
  unresolved_count: number;
  overdue_count: number;
  critical_or_high_count: number;
  accepted_review_count: number;
  accepted_reviews_due_count: number;
  items: WorklistRow[];
  accepted_reviews: WorklistRow[];
};

const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const day = /^\d{4}-\d{2}-\d{2}$/;
const severities = new Set(["critical", "high", "medium", "low", "informational"]);
const states = new Set(["open", "triaged", "remediation_approved"]);
const remediationTiming = new Set(["overdue", "due_today", "upcoming", "unscheduled"]);
const reviewTiming = new Set(["missing", "overdue", "due_today", "upcoming"]);

function validDay(value: unknown): boolean {
  return typeof value === "string" && day.test(value) && !Number.isNaN(Date.parse(`${value}T00:00:00Z`)) && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value;
}

/** Export only fixed classes and IDs; saved titles, notes and evidence never enter the CSV. */
export function reviewedSecurityWorklistCsv(preview: ReviewedSecurityWorklist, current: ReviewedSecurityWorklist): string {
  if (!current || !preview || JSON.stringify(current) !== JSON.stringify(preview) ||
      !uuid.test(current.assessment_id) || !validDay(current.as_of_utc) ||
      current.provenance !== "saved_assessor_records_not_independently_verified" ||
      !Array.isArray(current.items) || !Array.isArray(current.accepted_reviews) ||
      current.items.length > 1000 || current.accepted_reviews.length > 1000 ||
      current.unresolved_count !== current.items.length || current.accepted_review_count !== current.accepted_reviews.length ||
      ![current.unresolved_count, current.overdue_count, current.critical_or_high_count, current.accepted_review_count, current.accepted_reviews_due_count]
        .every((count) => Number.isInteger(count) && count >= 0 && count <= 1000)) {
    throw new Error("The remediation worklist changed or is invalid. Review the current worklist before saving.");
  }
  const seen = new Set<string>();
  const rows: string[] = [];
  for (const row of current.items) {
    if (!row || !uuid.test(row.finding_id) || seen.has(row.finding_id) || !severities.has(row.severity) ||
        !states.has(row.state ?? "") || !remediationTiming.has(row.timing) ||
        !(row.due_date === null || validDay(row.due_date)) ||
        (row.timing === "unscheduled") !== (row.due_date === null)) {
      throw new Error("The remediation worklist contains an invalid finding row.");
    }
    seen.add(row.finding_id);
    rows.push(["remediation", row.finding_id, row.severity, row.state, row.timing, row.due_date ?? ""].join(","));
  }
  for (const row of current.accepted_reviews) {
    if (!row || !uuid.test(row.finding_id) || seen.has(row.finding_id) || !severities.has(row.severity) ||
        !reviewTiming.has(row.timing) || !(row.review_due_date === null || validDay(row.review_due_date)) ||
        (row.timing === "missing") !== (row.review_due_date === null)) {
      throw new Error("The remediation worklist contains an invalid risk review row.");
    }
    seen.add(row.finding_id);
    rows.push(["accepted_risk_review", row.finding_id, row.severity, "accepted", row.timing, row.review_due_date ?? ""].join(","));
  }
  if (current.overdue_count !== current.items.filter((row) => row.timing === "overdue").length ||
      current.critical_or_high_count !== current.items.filter((row) => row.severity === "critical" || row.severity === "high").length ||
      current.accepted_reviews_due_count !== current.accepted_reviews.filter((row) => row.timing !== "upcoming").length) {
    throw new Error("The remediation worklist counts do not match its rows.");
  }
  return [
    "OMNI-X saved assessor records; not independent verification or proof of remediation",
    `assessment_id,${current.assessment_id}`,
    `as_of_utc,${current.as_of_utc}`,
    "kind,finding_id,severity,state,timing,due_date",
    ...rows,
    "",
  ].join("\r\n");
}
