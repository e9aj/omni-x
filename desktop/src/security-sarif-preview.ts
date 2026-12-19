export type SecuritySarifPreview = {
  target: string;
  sha256: string;
  results_seen: number;
  findings_imported: number;
  provenance: "unverified_external_report_no_scanner_execution";
};

export function parseSecuritySarifPreview(value: unknown, target: string): SecuritySarifPreview {
  const envelope = value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
  const preview = envelope?.preview && typeof envelope.preview === "object" && !Array.isArray(envelope.preview)
    ? envelope.preview as Record<string, unknown> : null;
  if (!envelope || Object.keys(envelope).sort().join("|") !== "execution|preview" ||
      envelope.execution !== "read_only_report_parse_no_scanner_or_target_contact" ||
      !preview || Object.keys(preview).sort().join("|") !== "findings_imported|provenance|results_seen|sha256|target" ||
      preview.target !== target || typeof preview.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(preview.sha256) ||
      typeof preview.results_seen !== "number" || !Number.isSafeInteger(preview.results_seen) ||
      preview.results_seen < 0 || preview.results_seen > 500 ||
      typeof preview.findings_imported !== "number" || !Number.isSafeInteger(preview.findings_imported) ||
      preview.findings_imported < 0 || preview.findings_imported > 200 ||
      preview.findings_imported > preview.results_seen ||
      preview.provenance !== "unverified_external_report_no_scanner_execution") {
    throw new Error("Guardian SARIF preview response is invalid.");
  }
  return preview as SecuritySarifPreview;
}
