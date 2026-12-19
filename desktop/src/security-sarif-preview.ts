export type SecuritySarifPreview = {
  target: string;
  sha256: string;
  results_seen: number;
  findings_imported: number;
  import_status: "available" | "already_imported";
  provenance: "unverified_external_report_no_scanner_execution";
};

export function parseSecuritySarifPreview(value: unknown, target: string): SecuritySarifPreview {
  const envelope = value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
  const preview = envelope?.preview && typeof envelope.preview === "object" && !Array.isArray(envelope.preview)
    ? envelope.preview as Record<string, unknown> : null;
  if (!envelope || Object.keys(envelope).sort().join("|") !== "execution|preview" ||
      envelope.execution !== "read_only_report_parse_no_scanner_or_target_contact" ||
      !preview || Object.keys(preview).sort().join("|") !== "findings_imported|import_status|provenance|results_seen|sha256|target" ||
      preview.target !== target || typeof preview.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(preview.sha256) ||
      typeof preview.results_seen !== "number" || !Number.isSafeInteger(preview.results_seen) ||
      preview.results_seen < 0 || preview.results_seen > 500 ||
      typeof preview.findings_imported !== "number" || !Number.isSafeInteger(preview.findings_imported) ||
      preview.findings_imported < 0 || preview.findings_imported > 200 ||
      preview.findings_imported > preview.results_seen ||
      (preview.import_status !== "available" && preview.import_status !== "already_imported") ||
      preview.provenance !== "unverified_external_report_no_scanner_execution") {
    throw new Error("Guardian SARIF preview response is invalid.");
  }
  return preview as SecuritySarifPreview;
}

export type SecuritySarifComparison = {
  target: string; baseline_sha256: string; current_sha256: string;
  baseline_results_seen: number; current_results_seen: number;
  baseline_findings_imported: number; current_findings_if_imported: number;
  status: "unchanged" | "changed_requires_owner_review";
  findings_changed: false;
  provenance: "unverified_external_report_read_only_comparison";
};

export function parseSecuritySarifComparison(value: unknown, target: string): SecuritySarifComparison {
  const envelope = value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
  const data = envelope?.comparison && typeof envelope.comparison === "object" && !Array.isArray(envelope.comparison)
    ? envelope.comparison as Record<string, unknown> : null;
  const keys = ["target", "baseline_sha256", "current_sha256", "baseline_results_seen", "current_results_seen",
    "baseline_findings_imported", "current_findings_if_imported", "status", "findings_changed", "provenance"];
  const count = (item: unknown, limit: number) => typeof item === "number" && Number.isSafeInteger(item) && item >= 0 && item <= limit;
  const digest = (item: unknown) => typeof item === "string" && /^[a-f0-9]{64}$/.test(item);
  const unchanged = data && data.baseline_sha256 === data.current_sha256 &&
    data.baseline_results_seen === data.current_results_seen &&
    data.baseline_findings_imported === data.current_findings_if_imported;
  if (!envelope || Object.keys(envelope).sort().join("|") !== "comparison|execution" ||
      envelope.execution !== "read_only_saved_report_comparison_no_scanner_or_target_contact" ||
      !data || Object.keys(data).sort().join("|") !== keys.sort().join("|") || data.target !== target ||
      !digest(data.baseline_sha256) || !digest(data.current_sha256) ||
      !count(data.baseline_results_seen, 500) || !count(data.current_results_seen, 500) ||
      !count(data.baseline_findings_imported, 200) || !count(data.current_findings_if_imported, 200) ||
      Number(data.baseline_findings_imported) > Number(data.baseline_results_seen) ||
      Number(data.current_findings_if_imported) > Number(data.current_results_seen) ||
      data.status !== (unchanged ? "unchanged" : "changed_requires_owner_review") ||
      data.findings_changed !== false || data.provenance !== "unverified_external_report_read_only_comparison") {
    throw new Error("Guardian SARIF comparison response is invalid.");
  }
  return data as SecuritySarifComparison;
}
