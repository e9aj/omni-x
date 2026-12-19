export type DependencyComparison = {
  path: string; rule_set: string; baseline_sha256: string; current_sha256: string;
  baseline_lock_sha256?: string; current_lock_sha256?: string;
  baseline_candidate_count: number; current_candidate_count: number;
  baseline_truncated: boolean; current_truncated: boolean;
  status: "unchanged" | "changed_requires_owner_review";
  finding_states_changed: false; provenance: string;
};

/** Verify the exact local comparison response before displaying its evidence. */
export function parseDependencyComparison(raw: unknown, path: string, lock: boolean): DependencyComparison {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid comparison.");
  const envelope = raw as { comparison?: DependencyComparison; execution?: string };
  const data = envelope.comparison;
  const canonical = path.trim().replaceAll("\\", "/");
  const filename = canonical.split("/").at(-1)?.toLowerCase();
  const rule = lock ? "omnix-package-lock-corroboration-v1" : filename === "package.json"
    ? "omnix-package-json-heuristics-v1" : filename === "pyproject.toml"
      ? "omnix-pyproject-heuristics-v1" : "omnix-requirements-heuristics-v1";
  const execution = lock ? "bounded_read_only_local_package_lock_comparison_no_write_or_network_execution"
    : filename === "package.json" ? "bounded_read_only_local_package_json_comparison_no_write_or_network_execution"
      : filename === "pyproject.toml" ? "bounded_read_only_local_pyproject_comparison_no_write_or_network_execution"
        : "bounded_read_only_local_requirements_comparison_no_write_or_network_execution";
  const digest = (value: unknown) => typeof value === "string" && /^[a-f0-9]{64}$/u.test(value);
  const count = (value: unknown) => typeof value === "number" && Number.isSafeInteger(value) && value >= 0 && value <= 10_000;
  const keys = ["path", "rule_set", "baseline_sha256", "current_sha256", "baseline_candidate_count",
    "current_candidate_count", "baseline_truncated", "current_truncated", "status", "finding_states_changed", "provenance",
    ...(lock ? ["baseline_lock_sha256", "current_lock_sha256"] : [])];
  if (Object.keys(envelope).sort().join("|") !== "comparison|execution" || !data ||
      Object.keys(data).sort().join("|") !== keys.sort().join("|") || envelope.execution !== execution ||
      (lock && filename !== "package.json") || data.path !== canonical || data.rule_set !== rule ||
      !digest(data.baseline_sha256) || !digest(data.current_sha256) ||
      (lock && (!digest(data.baseline_lock_sha256) || !digest(data.current_lock_sha256))) ||
      !count(data.baseline_candidate_count) || !count(data.current_candidate_count) ||
      typeof data.baseline_truncated !== "boolean" || typeof data.current_truncated !== "boolean" ||
      !["unchanged", "changed_requires_owner_review"].includes(data.status) ||
      data.finding_states_changed !== false || data.provenance !== (lock
        ? "bounded_read_only_local_lockfile_comparison_not_integrity_or_fix_verification"
        : "bounded_read_only_local_comparison_not_fix_verification") ||
      data.status === "unchanged" && (data.baseline_sha256 !== data.current_sha256 ||
        lock && data.baseline_lock_sha256 !== data.current_lock_sha256 ||
        data.baseline_candidate_count !== data.current_candidate_count || data.baseline_truncated !== data.current_truncated)) {
    throw new Error("Invalid comparison.");
  }
  return data;
}
