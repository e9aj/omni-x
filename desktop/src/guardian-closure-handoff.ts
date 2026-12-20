import { guardianClosureExceptions } from "./guardian-closure-exceptions";
import type { SecurityAssessment } from "./security-types";
import type { SecurityClosureReview } from "./security-closure-review";

const id = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;

/** Prepare a local, metadata-only follow-up for explicitly selected closure exceptions. */
export function guardianClosureHandoff(assessment: SecurityAssessment, review: SecurityClosureReview,
  worklist: unknown, selected: string[], now = Date.now() / 1000) {
  if (!Number.isFinite(now) || now <= 0 || !id.test(assessment.id) ||
      !/^[a-f0-9]{64}$/.test(review.snapshot_sha256) || review.provenance !== "saved_assessor_records_not_independently_verified" ||
      !["authorised", "active", "paused"].includes(assessment.state) ||
      typeof assessment.authorization_expires !== "number" || !Number.isFinite(assessment.authorization_expires) ||
      assessment.authorization_expires <= now || !Array.isArray(selected) || !selected.length ||
      selected.length > 10 || new Set(selected).size !== selected.length || selected.some(value => !id.test(value))) {
    throw new Error("Select one to ten exceptions in a currently authorised assessment.");
  }
  const exceptions = guardianClosureExceptions(assessment, review, worklist);
  const chosen = selected.map(value => {
    const row = exceptions.find(item => item.id === value);
    const finding = assessment.findings.find(item => item.id === value);
    if (!row || !finding || !assessment.targets.includes(finding.target)) throw new Error("A selected exception changed or is outside scope.");
    return row;
  });
  const text = ["Prepare a local defensive assessment closure follow-up for owner review.",
    `Saved assessment ID: ${assessment.id}`,
    ...chosen.map((row, index) => `${index + 1}. Finding ${row.id} · ${row.severity} · ${row.reason === "unresolved" ? "unresolved" : "accepted-risk review due"} · ${row.due ?? "no date recorded"}`),
    "For each selected exception, propose the missing evidence and owner review needed. These saved records are unverified. Do not execute tools, contact targets, change findings, renew authorisation or close the assessment."
  ].join("\n");
  return { text, revision: JSON.stringify([assessment.id, assessment.updated, assessment.authorization_expires,
    review.snapshot_sha256, review.as_of_utc, chosen.map(row => [row.id, row.severity, row.reason, row.due])]) };
}
