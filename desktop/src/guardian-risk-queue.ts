import type { SecurityAssessment, SecurityFinding } from "./security-types";

export type RiskQueueEntry = {
  assessmentId: string; assessmentUpdated: number; assessmentTitle: string;
  findingId: string; findingUpdated: number; findingTitle: string; severity: SecurityFinding["severity"];
  due: string | null; timing: "missing" | "overdue" | "today" | "upcoming";
  access: "review" | "renew_authorisation" | "closed";
};
const severityOrder = { critical: 0, high: 1, medium: 2, low: 3, informational: 4 };
const timingOrder = { missing: 0, overdue: 1, today: 2, upcoming: 3 };

function validDate(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = Date.parse(value + "T00:00:00Z");
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 10) === value;
}

/** Derive a local queue from the assessment records already loaded by Guardian. */
export function guardianRiskQueue(assessments: SecurityAssessment[], now: number): RiskQueueEntry[] {
  if (!Number.isFinite(now) || now <= 0 || now > 253402300799 || assessments.length > 100) throw new Error("Invalid assessment queue.");
  const today = new Date(now * 1000).toISOString().slice(0, 10);
  const rows: RiskQueueEntry[] = [];
  const seen = new Set<string>();
  for (const assessment of assessments) {
    if (!Array.isArray(assessment.findings) || assessment.findings.length > 1000) throw new Error("Invalid assessment queue.");
    for (const finding of assessment.findings) {
      if (finding.state !== "accepted") continue;
      if (finding.assessment_id !== assessment.id || seen.has(finding.id) ||
          !Object.hasOwn(severityOrder, finding.severity) || !Number.isFinite(finding.updated) || finding.updated <= 0 ||
          !Number.isFinite(assessment.updated) || assessment.updated <= 0 ||
          !/^[a-f0-9-]{36}$/.test(assessment.id) || !/^[a-f0-9-]{36}$/.test(finding.id) ||
          typeof finding.title !== "string" || !finding.title.trim() || finding.title.length > 160 ||
          typeof assessment.title !== "string" || !assessment.title.trim() || assessment.title.length > 120) throw new Error("Invalid accepted-risk record.");
      seen.add(finding.id);
      const raw = finding.risk_acceptance?.review_due_date;
      if (raw != null && !validDate(raw)) throw new Error("Invalid accepted-risk review date.");
      const due = raw ?? null;
      const timing = !due ? "missing" : due < today ? "overdue" : due === today ? "today" : "upcoming";
      const access = assessment.state === "closed" ? "closed" :
        !["authorised", "active", "paused"].includes(assessment.state) ||
        !assessment.authorization_expires || assessment.authorization_expires <= now ? "renew_authorisation" : "review";
      rows.push({ assessmentId: assessment.id, assessmentUpdated: assessment.updated, assessmentTitle: assessment.title,
        findingId: finding.id, findingUpdated: finding.updated, findingTitle: finding.title,
        severity: finding.severity, due, timing, access });
    }
  }
  return rows.sort((a, b) => timingOrder[a.timing] - timingOrder[b.timing] ||
    (a.due ?? "").localeCompare(b.due ?? "") || severityOrder[a.severity] - severityOrder[b.severity] ||
    a.assessmentId.localeCompare(b.assessmentId) || a.findingId.localeCompare(b.findingId));
}

/** A fresh local response must still contain the same accepted-risk revision. */
export function verifyGuardianRiskQueueEntry(raw: unknown, entry: RiskQueueEntry, now: number): boolean {
  if (!raw || typeof raw !== "object") return false;
  const assessment = (raw as { assessment?: SecurityAssessment }).assessment;
  if (!assessment || assessment.id !== entry.assessmentId || assessment.updated !== entry.assessmentUpdated ||
      !Array.isArray(assessment.findings)) return false;
  try {
    const fresh = guardianRiskQueue([assessment], now).find((row) => row.findingId === entry.findingId);
    return !!fresh && JSON.stringify(fresh) === JSON.stringify(entry);
  } catch { return false; }
}
