export type ReportReceipt = {
  event_id: number; created: number; format: "sarif" | "bandit"; sha256: string;
  target: string; results_seen: number; findings_imported: number; provenance: "unverified";
};
export type ReportHistory = {
  assessment_id: string; updated: number; target: string; receipts: ReportReceipt[]; next_before_id: number | null;
  comparison: null | { baseline_id: number; current_id: number; results_count_difference: number;
    imported_count_difference: number; same_digest: boolean; receipts: [ReportReceipt, ReportReceipt] };
  provenance: "saved_unverified_receipts_no_finding_comparison";
};

const id = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) && value > 0;
const count = (value: unknown, max: number): value is number =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= 0 && value <= max;

/** Reject unexpected response fields, stale revisions and mismatched comparison receipts. */
export function requireReportHistory(raw: unknown, assessmentId: string, updated: number, target: string,
  baseline: number | null, current: number | null, before: number | null = null): ReportHistory {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid report history.");
  const data = raw as ReportHistory;
  if (Object.keys(data).sort().join("|") !== "assessment_id|comparison|next_before_id|provenance|receipts|target|updated" ||
      data.assessment_id !== assessmentId || data.updated !== updated || data.target !== target ||
      data.provenance !== "saved_unverified_receipts_no_finding_comparison" ||
      !Array.isArray(data.receipts) || data.receipts.length > 20 ||
      !(data.next_before_id === null || id(data.next_before_id) && (before === null || data.next_before_id < before)) ||
      !(before === null || id(before))) throw new Error("Invalid report history.");
  function validateReceipt(receipt: ReportReceipt) {
    if (!receipt || typeof receipt !== "object" ||
        Object.keys(receipt).sort().join("|") !== "created|event_id|findings_imported|format|provenance|results_seen|sha256|target" ||
        !id(receipt.event_id) || !Number.isFinite(receipt.created) ||
        receipt.created <= 0 || receipt.created > 253402300799 || !["sarif", "bandit"].includes(receipt.format) ||
        typeof receipt.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(receipt.sha256) ||
        receipt.target !== target || !count(receipt.results_seen, 500) ||
        !count(receipt.findings_imported, Math.min(200, receipt.results_seen)) || receipt.provenance !== "unverified") {
      throw new Error("Invalid report receipt.");
    }
  }
  const seen = new Set<number>();
  let previous = before ?? Infinity;
  for (const receipt of data.receipts) {
    validateReceipt(receipt);
    if (seen.has(receipt.event_id) || receipt.event_id >= previous) throw new Error("Invalid receipt order.");
    seen.add(receipt.event_id); previous = receipt.event_id;
  }
  if (data.next_before_id !== null && data.receipts.length && data.next_before_id > previous) throw new Error("Invalid receipt cursor.");
  if (baseline === null && current === null) {
    if (data.comparison !== null) throw new Error("Unexpected report comparison.");
  } else {
    const comparison = data.comparison;
    if (!comparison || !Array.isArray(comparison.receipts) || comparison.receipts.length !== 2) throw new Error("Invalid report comparison.");
    const [first, second] = comparison.receipts;
    validateReceipt(first); validateReceipt(second);
    if (first.event_id !== baseline || second.event_id !== current || first.event_id === second.event_id || first.format !== second.format ||
        Object.keys(comparison).sort().join("|") !== "baseline_id|current_id|imported_count_difference|receipts|results_count_difference|same_digest" ||
        comparison.baseline_id !== baseline || comparison.current_id !== current ||
        comparison.results_count_difference !== second.results_seen - first.results_seen ||
        comparison.imported_count_difference !== second.findings_imported - first.findings_imported ||
        comparison.same_digest !== (first.sha256 === second.sha256)) throw new Error("Invalid report comparison.");
  }
  return data;
}
