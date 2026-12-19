export type SecurityReviewComparison = {
  path: string;
  rule_set: "omnix-python-patterns-v2" | "omnix-python-secret-candidates-v1";
  baseline_sha256: string;
  current_sha256: string;
  baseline_candidate_count: number;
  current_candidate_count: number;
  status: "unchanged" | "changed_requires_owner_review";
  finding_states_changed: false;
  provenance: "bounded_read_only_local_comparison_not_fix_verification";
};

export function parseSecurityReviewComparison(value: unknown, path: string, kind: "source" | "secret"): SecurityReviewComparison {
  const envelope = value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
  const data = envelope?.comparison && typeof envelope.comparison === "object" && !Array.isArray(envelope.comparison)
    ? envelope.comparison as Record<string, unknown> : null;
  const keys = ["path", "rule_set", "baseline_sha256", "current_sha256", "baseline_candidate_count",
    "current_candidate_count", "status", "finding_states_changed", "provenance"];
  const canonical = path.trim().replaceAll("\\", "/");
  const expectedRule = kind === "source" ? "omnix-python-patterns-v2" : "omnix-python-secret-candidates-v1";
  const count = (item: unknown) => Number.isSafeInteger(item) && typeof item === "number" && item >= 0 && item <= 50;
  if (!envelope || Object.keys(envelope).sort().join("|") !== "comparison|execution" ||
      envelope.execution !== "bounded_read_only_local_python_comparison_no_code_or_network_execution" ||
      !data || Object.keys(data).sort().join("|") !== [...keys].sort().join("|") ||
      data.path !== canonical || data.rule_set !== expectedRule ||
      typeof data.baseline_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(data.baseline_sha256) ||
      typeof data.current_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(data.current_sha256) ||
      !count(data.baseline_candidate_count) || !count(data.current_candidate_count) ||
      data.finding_states_changed !== false || data.provenance !== "bounded_read_only_local_comparison_not_fix_verification" ||
      data.status !== ((data.baseline_sha256 === data.current_sha256 && data.baseline_candidate_count === data.current_candidate_count)
        ? "unchanged" : "changed_requires_owner_review")) {
    throw new Error("Guardian review comparison response is invalid.");
  }
  return data as SecurityReviewComparison;
}
