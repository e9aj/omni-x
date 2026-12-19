export type BanditPreview = { target: string; sha256: string; results_seen: number; findings_imported: number;
  import_status: "available" | "already_imported";
  provenance: "unverified_external_report_no_scanner_execution" };

export function requireBanditPreview(value: unknown, target: string): BanditPreview {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Bandit preview is invalid.");
  const envelope = value as Record<string, unknown>;
  const preview = envelope.preview as Record<string, unknown> | undefined;
  if (Object.keys(envelope).sort().join("|") !== "execution|preview" ||
      envelope.execution !== "read_only_report_parse_no_scanner_or_target_contact" || !preview ||
      typeof preview !== "object" || Array.isArray(preview) || Object.keys(preview).sort().join("|") !== "findings_imported|import_status|provenance|results_seen|sha256|target" ||
      preview.target !== target || typeof preview.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(preview.sha256) ||
      typeof preview.results_seen !== "number" || !Number.isSafeInteger(preview.results_seen) || preview.results_seen < 0 || preview.results_seen > 200 ||
      preview.findings_imported !== preview.results_seen || (preview.import_status !== "available" && preview.import_status !== "already_imported") ||
      preview.provenance !== "unverified_external_report_no_scanner_execution") {
    throw new Error("Bandit preview is invalid.");
  }
  return preview as BanditPreview;
}

export type BanditComparison = {
  target: string; baseline_sha256: string; current_sha256: string; baseline_results_seen: number;
  current_results_seen: number; status: "unchanged" | "changed_requires_owner_review";
  findings_changed: false; provenance: "unverified_external_report_read_only_comparison";
};

export function requireBanditComparison(value: unknown, preview: BanditPreview): BanditComparison {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Bandit comparison is invalid.");
  const envelope = value as Record<string, unknown>;
  const data = envelope.comparison as Record<string, unknown> | undefined;
  if (Object.keys(envelope).sort().join("|") !== "comparison|execution" ||
      envelope.execution !== "read_only_saved_report_comparison_no_scanner_or_target_contact" ||
      !data || typeof data !== "object" || Array.isArray(data) ||
      Object.keys(data).sort().join("|") !== "baseline_results_seen|baseline_sha256|current_results_seen|current_sha256|findings_changed|provenance|status|target" ||
      data.target !== preview.target || data.current_sha256 !== preview.sha256 || data.current_results_seen !== preview.results_seen ||
      typeof data.baseline_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(data.baseline_sha256) ||
      typeof data.baseline_results_seen !== "number" || !Number.isSafeInteger(data.baseline_results_seen) ||
      data.baseline_results_seen < 0 || data.baseline_results_seen > 200 ||
      data.status !== (data.baseline_sha256 === preview.sha256 && data.baseline_results_seen === preview.results_seen
        ? "unchanged" : "changed_requires_owner_review") ||
      data.findings_changed !== false || data.provenance !== "unverified_external_report_read_only_comparison") {
    throw new Error("Bandit comparison changed or is invalid. Preview the file again.");
  }
  return data as BanditComparison;
}
