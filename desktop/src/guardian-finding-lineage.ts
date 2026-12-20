const ID = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const STATES = ["open", "triaged", "remediation_approved", "fixed", "accepted"];
const SEVERITIES = ["critical", "high", "medium", "low", "informational"];
export type FindingAncestor = { assessment_id: string; finding_id: string; assessment_title: string;
  title: string; severity: string; state: string; updated: number };
export type FindingLineage = { assessment_id: string; finding_id: string; updated: number;
  ancestors: FindingAncestor[]; truncated: boolean; provenance: string };

export function parseFindingLineage(raw: unknown, assessmentId: string, findingId: string, updated: number): FindingLineage {
  if (!raw || typeof raw !== "object") throw new Error("Invalid finding lineage.");
  const data = raw as FindingLineage;
  if (Object.keys(data).some((key) => !["assessment_id", "finding_id", "updated", "ancestors", "truncated", "provenance"].includes(key)) ||
      data.assessment_id !== assessmentId || data.finding_id !== findingId || data.updated !== updated ||
      data.provenance !== "saved_links_current_metadata_not_historical_verification" || typeof data.truncated !== "boolean" ||
      !Array.isArray(data.ancestors) || data.ancestors.length > 10 || data.truncated && data.ancestors.length !== 10) {
    throw new Error("Finding lineage changed or is invalid.");
  }
  const seen = new Set([`${assessmentId}:${findingId}`]);
  for (const row of data.ancestors) {
    const key = `${row?.assessment_id}:${row?.finding_id}`;
    if (!row || Object.keys(row).some((field) => !["assessment_id", "finding_id", "assessment_title", "title", "severity", "state", "updated"].includes(field)) ||
        !ID.test(row.assessment_id) || !ID.test(row.finding_id) || seen.has(key) ||
        [row.title, row.assessment_title].some((title) => typeof title !== "string" || !title.trim() || title.length > 160 || /[\u0000-\u001f\u007f-\u009f]/.test(title)) ||
        !SEVERITIES.includes(row.severity) || !STATES.includes(row.state) || !Number.isFinite(row.updated) || row.updated <= 0) {
      throw new Error("Invalid finding lineage entry.");
    }
    seen.add(key);
  }
  return data;
}
