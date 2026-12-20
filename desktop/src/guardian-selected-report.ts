const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const SEVERITIES = ["critical", "high", "medium", "low", "informational"];
const STATES = ["open", "triaged", "remediation_approved", "fixed", "accepted"];
export const REPORT_FIELDS = ["title", "guidance", "target", "plan"] as const;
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

