const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const LEVELS = {
  critical: "error", high: "error", medium: "warning", low: "note", informational: "none",
} as const;
const STATES = ["open", "triaged", "remediation_approved", "fixed", "accepted"] as const;

type Severity = keyof typeof LEVELS;
type State = typeof STATES[number];

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Saved assessment metadata is invalid.");
  return value as Record<string, unknown>;
}

/** Construct a deliberately limited SARIF document from saved finding metadata only. */
export function savedAssessmentSarif(value: unknown): { assessmentId: string; text: string } {
  const assessment = record(value);
  if (typeof assessment.id !== "string" || !UUID.test(assessment.id) || !Array.isArray(assessment.findings)) {
    throw new Error("Saved assessment metadata is invalid.");
  }
  if (assessment.findings.length > 200) throw new Error("This assessment exceeds the 200-finding export limit. Nothing was exported.");
  const seen = new Set<string>();
  const results = assessment.findings.map((value: unknown) => {
    const finding = record(value);
    if (typeof finding.id !== "string" || !UUID.test(finding.id) ||
        finding.assessment_id !== assessment.id || seen.has(finding.id.toLowerCase()) ||
        typeof finding.severity !== "string" || !Object.hasOwn(LEVELS, finding.severity) ||
        typeof finding.state !== "string" || !STATES.includes(finding.state as State)) {
      throw new Error("A saved finding has invalid metadata. Nothing was exported.");
    }
    seen.add(finding.id.toLowerCase());
    const severity = finding.severity as Severity;
    return {
      ruleId: `OMNIX-SAVED-${severity.toUpperCase()}`,
      guid: finding.id.toLowerCase(),
      level: LEVELS[severity],
      message: { text: "Saved OMNI-X finding; metadata only." },
      properties: { severity, state: finding.state },
    };
  });
  const rules = (Object.keys(LEVELS) as Severity[]).map((severity) => ({
    id: `OMNIX-SAVED-${severity.toUpperCase()}`,
    shortDescription: { text: `Saved finding with ${severity} severity` },
    defaultConfiguration: { level: LEVELS[severity] },
  }));
  const document = {
    $schema: "https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/schemas/sarif-schema-2.1.0.json",
    version: "2.1.0",
    runs: [{
      tool: { driver: { name: "OMNI-X saved assessment metadata", rules } },
      properties: { assessmentId: assessment.id.toLowerCase(), provenance: "Saved assessor records; not independently verified." },
      results,
    }],
  };
  return { assessmentId: assessment.id, text: JSON.stringify(document, null, 2) + "\n" };
}
