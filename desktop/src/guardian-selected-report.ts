const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const SEVERITIES = ["critical", "high", "medium", "low", "informational"];
const STATES = ["open", "triaged", "remediation_approved", "fixed", "accepted"];
export const REPORT_FIELDS = ["title", "guidance", "target", "plan", "decisions"] as const;
export type ReportField = typeof REPORT_FIELDS[number];
export type SelectedReport = { assessmentId: string; updated: number; ids: string[]; fields: ReportField[]; text: string };
const SECRET = /\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*\S+|\bbearer\s+[A-Za-z0-9._~+/-]{12,}|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}/gi;
const EMAIL = /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/gi;
const URL_CREDENTIALS = /([a-z][a-z0-9+.-]*:\/\/)[^\s/@]+@/gi;

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Saved report data is invalid.");
  return value as Record<string, unknown>;
}

function safeText(value: unknown, limit: number): string {
  if (typeof value !== "string" || value.length > limit) throw new Error("A selected report field is invalid or too long.");
  return value.replace(URL_CREDENTIALS, "$1[redacted]@").replace(SECRET, "[redacted credential]")
    .replace(EMAIL, "[redacted email]").replace(/\r\n?/g, "\n").replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/g, "");
}

// User-controlled content is rendered as inert fenced text. The fence cannot occur in its contents.
function block(value: string): string {
  const longest = Math.max(0, ...(value.match(/~+/g) ?? []).map((part) => part.length));
  if (longest > 64) throw new Error("A selected field contains an unsupported Markdown fence.");
  const fence = "~".repeat(Math.max(3, longest + 1));
  return fence + "text\n" + value + "\n" + fence;
}

function utcTime(value: unknown): string {
  if (typeof value !== "number" || !Number.isFinite(value) || value <= 0 || value > 253402300799) {
    throw new Error("A saved decision timestamp is invalid.");
  }
  return new Date(value * 1000).toISOString();
}

function calendarDate(value: unknown): string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) throw new Error("A saved review date is invalid.");
  const date = new Date(value + "T00:00:00Z");
  if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== value) throw new Error("A saved review date is invalid.");
  return value;
}

/** Build a selective report from saved records only. No filesystem or network access. */
export function selectedGuardianReport(value: unknown, ids: string[], fields: ReportField[]): SelectedReport {
  const assessment = record(value);
  if (typeof assessment.id !== "string" || !UUID.test(assessment.id) ||
      typeof assessment.updated !== "number" || !Number.isFinite(assessment.updated) ||
      !Array.isArray(assessment.findings) || ids.length < 1 || ids.length > 20 ||
      ids.some((id) => typeof id !== "string" || !UUID.test(id)) ||
      new Set(ids.map((id) => id.toLowerCase())).size !== ids.length ||
      fields.some((field) => !REPORT_FIELDS.includes(field)) || new Set(fields).size !== fields.length) {
    throw new Error("Select 1–20 valid saved findings and supported fields.");
  }
  const wanted = new Set(ids.map((id) => id.toLowerCase()));
  const found = new Map<string, Record<string, unknown>>();
  for (const raw of assessment.findings) {
    const finding = record(raw);
    if (typeof finding.id !== "string" || !wanted.has(finding.id.toLowerCase())) continue;
    const id = finding.id.toLowerCase();
    if (found.has(id) || finding.assessment_id !== assessment.id ||
        typeof finding.severity !== "string" || !SEVERITIES.includes(finding.severity) ||
        typeof finding.state !== "string" || !STATES.includes(finding.state)) {
      throw new Error("Selected finding metadata is invalid.");
    }
    found.set(id, finding);
  }
  if (found.size !== wanted.size) throw new Error("A selected finding is no longer available.");
  const orderedIds = ids.map((id) => id.toLowerCase()).sort();
  const orderedFields = REPORT_FIELDS.filter((field) => fields.includes(field));
  const lines = ["# OMNI-X selected Guardian findings", "",
    "Selected saved records only. Assessment and remediation statements are owner-recorded and are not independently verified.",
    "", `Assessment: ${assessment.id.toLowerCase()}`, `Saved revision: ${assessment.updated}`,
    `Selected findings: ${orderedIds.length}`, `Optional fields: ${orderedFields.join(", ") || "none"}`];
  for (const id of orderedIds) {
    const finding = found.get(id)!;
    lines.push("", `## Finding ${id}`, "", `Severity: ${finding.severity}`, `State: ${finding.state}`);
    const add = (label: string, data: unknown, limit: number) => {
      if (data === null || data === undefined || data === "") return;
      lines.push("", `### ${label}`, "", block(safeText(data, limit)));
    };
    if (orderedFields.includes("title")) add("Title", finding.title, 160);
    if (orderedFields.includes("guidance")) {
      add("Summary", finding.summary, 2000);
      add("Recommendation", finding.recommendation, 2000);
    }
    if (orderedFields.includes("target")) add("Target", finding.target, 400);
    if (orderedFields.includes("plan") && finding.remediation != null) {
      const plan = record(finding.remediation);
      add("Remediation owner", plan.owner, 120);
      add("Remediation due date", plan.due_date, 10);
      add("Remediation plan", plan.plan, 2000);
    }
    if (orderedFields.includes("decisions")) {
      if (finding.latest_retest != null) {
        const retest = record(finding.latest_retest);
        if (typeof retest.outcome !== "string" || !["pass", "fail", "inconclusive"].includes(retest.outcome) ||
            retest.provenance !== "owner_attested_unverified" || typeof retest.after_plan_approval !== "boolean") {
          throw new Error("Saved retest metadata is invalid.");
        }
        lines.push("", "### Latest recorded retest", "", "Owner-attested, unverified.",
          `Outcome: ${retest.outcome}`, `Recorded UTC: ${utcTime(retest.recorded_at)}`,
          `Recorded plan revision UTC: ${utcTime(retest.plan_updated)}`,
          `Recorded after a plan approval: ${retest.after_plan_approval ? "yes" : "no"}`);
      } else lines.push("", "### Latest recorded retest", "", "No saved retest recorded.");
      if (finding.risk_acceptance != null) {
        const risk = record(finding.risk_acceptance);
        if (finding.state !== "accepted" || !Number.isSafeInteger(risk.review_count) ||
            typeof risk.review_count !== "number" || risk.review_count < 0 || risk.review_count > 20) {
          throw new Error("Saved risk decision metadata is invalid.");
        }
        lines.push("", "### Current recorded risk acceptance", "", "Owner-recorded, unverified.",
          `Accepted UTC: ${utcTime(risk.accepted_at)}`, `Last review UTC: ${utcTime(risk.reviewed_at)}`,
          `Review due: ${calendarDate(risk.review_due_date)}`, `Recorded subsequent reviews: ${risk.review_count}`);
      } else lines.push("", "### Current recorded risk acceptance", "", "No current risk acceptance recorded.");
    }
  }
  return { assessmentId: assessment.id, updated: assessment.updated, ids: orderedIds, fields: orderedFields, text: lines.join("\n") + "\n" };
}

/** Rebuild from a fresh local read before allowing the exact reviewed bytes to be saved. */
export function selectedGuardianReportStillCurrent(preview: SelectedReport, current: unknown): boolean {
  try {
    const latest = selectedGuardianReport(current, preview.ids, preview.fields);
    return latest.assessmentId === preview.assessmentId && latest.updated === preview.updated && latest.text === preview.text;
  } catch { return false; }
}

/** Recheck the saved selection immediately before offering the native save dialogue. */
export async function saveSelectedGuardianReport(
  preview: SelectedReport,
  read: () => Promise<unknown>,
  save: (text: string) => Promise<boolean>,
  isCurrent: () => boolean,
): Promise<boolean> {
  const saved = await read();
  if (!isCurrent() || !selectedGuardianReportStillCurrent(preview, saved)) {
    throw new Error("The reviewed selection is no longer current.");
  }
  return save(preview.text);
}

