export type BanditPreview = { target: string; sha256: string; results_seen: number; findings_imported: number;
  provenance: "unverified_external_report_no_scanner_execution" };

export function requireBanditPreview(value: unknown, target: string): BanditPreview {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Bandit preview is invalid.");
  const envelope = value as Record<string, unknown>;
  const preview = envelope.preview as Record<string, unknown> | undefined;
  if (Object.keys(envelope).sort().join("|") !== "execution|preview" ||
      envelope.execution !== "read_only_report_parse_no_scanner_or_target_contact" || !preview ||
      typeof preview !== "object" || Array.isArray(preview) || Object.keys(preview).sort().join("|") !== "findings_imported|provenance|results_seen|sha256|target" ||
      preview.target !== target || typeof preview.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(preview.sha256) ||
      typeof preview.results_seen !== "number" || !Number.isSafeInteger(preview.results_seen) || preview.results_seen < 0 || preview.results_seen > 200 ||
      preview.findings_imported !== preview.results_seen || preview.provenance !== "unverified_external_report_no_scanner_execution") {
    throw new Error("Bandit preview is invalid.");
  }
  return preview as BanditPreview;
}
