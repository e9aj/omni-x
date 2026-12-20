import type { SecurityAssessment, SecurityFinding, SecurityNextAction } from "./security-types";

type Timing = "overdue" | "today" | "upcoming" | "unscheduled";
export type RemediationQueueEntry = {
  assessmentId: string; assessmentUpdated: number; assessmentTitle: string;
  findingId: string; findingUpdated: number; findingTitle: string;
  severity: SecurityFinding["severity"]; timing: Timing; due: string | null;
  action: SecurityNextAction;
};
const severityOrder = { critical: 0, high: 1, medium: 2, low: 3, informational: 4 };
const timingOrder = { overdue: 0, today: 1, upcoming: 2, unscheduled: 3 };
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
function validDate(value: unknown): value is string {
  if (typeof value !== "string" || !/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = Date.parse(value + "T00:00:00Z");
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 10) === value;
}

/** Summarise saved unresolved findings from the already loaded assessments. */
export function guardianRemediationQueue(assessments: SecurityAssessment[], now: number): RemediationQueueEntry[] {
  if (!Number.isFinite(now) || now <= 0 || now > 253402300799 || assessments.length > 100) throw new Error("Invalid queue.");
  const today = new Date(now * 1000).toISOString().slice(0, 10);
  const rows: RemediationQueueEntry[] = [];
  const seen = new Set<string>();
  for (const a of assessments) {
    if (!uuid.test(a.id) || !Number.isFinite(a.updated) || a.updated <= 0 || typeof a.title !== "string" ||
        !a.title.trim() || a.title.length > 120 || !Array.isArray(a.findings) || a.findings.length > 1000 ||
        !["draft", "authorised", "active", "paused", "closed"].includes(a.state)) throw new Error("Invalid assessment.");
    for (const f of a.findings) {
      if (f.state === "fixed" || f.state === "accepted") continue;
      if (!["open", "triaged", "remediation_approved"].includes(f.state) || !uuid.test(f.id) || f.assessment_id !== a.id ||
          seen.has(f.id) || !Object.hasOwn(severityOrder, f.severity) || !Number.isFinite(f.updated) || f.updated <= 0 ||
          typeof f.title !== "string" || !f.title.trim() || f.title.length > 160) throw new Error("Invalid finding.");
      seen.add(f.id);
      const r = f.remediation;
      const due = r?.due_date ?? null;
      if (due !== null && !validDate(due)) throw new Error("Invalid remediation date.");
      const timing: Timing = !due ? "unscheduled" : due < today ? "overdue" : due === today ? "today" : "upcoming";
      const action: SecurityNextAction = a.state === "closed" ? "closed_record" :
        f.state === "open" ? "triage" : f.state === "triaged" ?
          r?.owner && r.plan ? "approve_plan" : "prepare_plan" :
          !r?.owner || !r.plan || r.approval_current !== true ? "review_approval" :
          f.latest_retest && (f.latest_retest.outcome !== "pass" || f.latest_retest.after_plan_approval !== true) ? "review_retest" :
          r.verification_note && r.verification_current === true ? "review_fix" : "record_verification";
      rows.push({ assessmentId: a.id, assessmentUpdated: a.updated, assessmentTitle: a.title,
        findingId: f.id, findingUpdated: f.updated, findingTitle: f.title, severity: f.severity, timing, due, action });
    }
  }
  return rows.sort((a, b) => timingOrder[a.timing] - timingOrder[b.timing] ||
    (a.due ?? "").localeCompare(b.due ?? "") || severityOrder[a.severity] - severityOrder[b.severity] ||
    a.assessmentId.localeCompare(b.assessmentId) || a.findingId.localeCompare(b.findingId));
}

/** Recheck the exact saved assessment and finding before navigation. */
export function verifyRemediationQueueEntry(raw: unknown, entry: RemediationQueueEntry, now: number): boolean {
  if (!raw || typeof raw !== "object") return false;
  const a = (raw as { assessment?: SecurityAssessment }).assessment;
  if (!a || a.id !== entry.assessmentId || a.updated !== entry.assessmentUpdated) return false;
  try {
    const fresh = guardianRemediationQueue([a], now).find(row => row.findingId === entry.findingId);
    return !!fresh && JSON.stringify(fresh) === JSON.stringify(entry);
  } catch { return false; }
}
