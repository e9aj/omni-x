import { guardianTaskDraft } from "./guardian-task-draft";
import { SECURITY_NEXT_ACTIONS, type SecurityAssessment, type SecurityRemediationWorklist, type SecurityNextAction } from "./security-types";

/** Build a metadata-only draft from an explicitly ordered selection of saved findings. */
export function guardianWorklistDraft(assessment: SecurityAssessment, ids: string[], now = Date.now() / 1000) {
  if (!["authorised", "active", "paused"].includes(assessment.state) ||
      typeof assessment.authorization_expires !== "number" || !Number.isFinite(assessment.authorization_expires) ||
      assessment.authorization_expires <= now || !Array.isArray(assessment.targets) ||
      !Array.isArray(ids) || ids.length < 1 || ids.length > 10 || new Set(ids).size !== ids.length) {
    throw new Error("Select one to ten findings in a currently authorised assessment.");
  }
  const findings = ids.map((id) => {
    const matches = assessment.findings.filter((finding) => finding.id === id);
    if (matches.length !== 1 || !assessment.targets.includes(matches[0].target)) {
      throw new Error("A selected finding is missing or outside the saved scope.");
    }
    // Reuse the single-finding eligibility and identifier checks.
    guardianTaskDraft(assessment, matches[0]);
    return matches[0];
  });
  const text = ["Prepare a local defensive remediation review for owner approval.",
    "Review these saved findings in the selected order:",
    ...findings.map((finding, index) => `${index + 1}. Finding ${finding.id} · ${finding.severity} · ${finding.state}`),
    `Saved assessment ID: ${assessment.id}`,
    "Treat all records as unverified. Return a proposed review checklist and identify missing evidence for each finding. Do not run tools, contact targets, change settings or mark findings fixed."].join("\n");
  return { text, revision: JSON.stringify([assessment.id, assessment.updated, assessment.authorization_expires,
    findings.map((finding) => [finding.id, finding.updated])]) };
}

/** Bind selected review actions to the saved worklist as well as the findings. */
export function guardianWorklistActionDraft(assessment: SecurityAssessment, worklist: SecurityRemediationWorklist,
  ids: string[], now = Date.now() / 1000) {
  const base = guardianWorklistDraft(assessment, ids, now);
  const day = worklist?.as_of_utc;
  const date = typeof day === "string" ? new Date(day + "T00:00:00Z") : new Date(NaN);
  if (!worklist || worklist.assessment_id !== assessment.id ||
      worklist.provenance !== "saved_assessor_records_not_independently_verified" ||
      !/^\d{4}-\d{2}-\d{2}$/.test(day) || !Number.isFinite(date.getTime()) ||
      date.toISOString().slice(0, 10) !== day || !Array.isArray(worklist.items) || worklist.items.length > 1000) {
    throw new Error("The saved remediation worklist is invalid. Refresh it before reviewing.");
  }
  const rows = ids.map((id) => {
    const finding = assessment.findings.find((item) => item.id === id)!;
    const matches = worklist.items.filter((item) => item && item.finding_id === id);
    const row = matches[0];
    const allowed: Record<string, readonly SecurityNextAction[]> = {
      open: ["triage"], triaged: ["prepare_plan", "approve_plan"],
      remediation_approved: ["review_approval", "review_retest", "record_verification", "review_fix"],
    };
    const due = finding.remediation?.due_date ?? null;
    const parsed = due === null ? null : new Date(due + "T00:00:00Z");
    if (matches.length !== 1 || row.severity !== finding.severity || row.state !== finding.state ||
        row.due_date !== due || !allowed[finding.state]?.includes(row.next_action) ||
        (due !== null && (!/^\d{4}-\d{2}-\d{2}$/.test(due) || !parsed ||
          !Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== due))) {
      throw new Error("A selected worklist action changed or is invalid. Refresh and review it again.");
    }
    const timing = due === null ? "unscheduled" : due < day ? "overdue" : due === day ? "due_today" : "upcoming";
    if (row.timing !== timing) throw new Error("A selected worklist date is inconsistent.");
    return { id, severity: finding.severity, state: finding.state, action: row.next_action, due, timing };
  });
  const text = ["Prepare a local defensive remediation review for owner approval.",
    `Saved assessment ID: ${assessment.id} · worklist date: ${day} UTC`,
    ...rows.map((row, index) => `${index + 1}. Finding ${row.id} · ${row.severity} · ${row.state} · ${SECURITY_NEXT_ACTIONS[row.action]} · ${row.due ?? "No due date"}`),
    "Treat these as unverified assessor records. Identify missing evidence and propose a review checklist for each finding.",
    "Do not run tools, contact targets, change settings or mark findings fixed."].join("\n");
  return { text, revision: JSON.stringify([base.revision, day, rows]) };
}
