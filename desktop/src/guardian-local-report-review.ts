export type LocalReportRow = { rule: string; severity: "high" | "medium" | "low" | "informational"; line?: number };
export type LocalReportFormat = "bandit" | "sarif";

/** Read only the metadata already accepted by the backend preview. */
export async function reviewLocalReport(file: File, format: LocalReportFormat, digest: string, count: number): Promise<LocalReportRow[]> {
  if (!file || file.size < 1 || file.size > 600_000 || !/^[a-f0-9]{64}$/.test(digest) ||
      !Number.isSafeInteger(count) || count < 0 || count > 200) throw new Error("Invalid report preview.");
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error("Report changed.");
  const hash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map(n => n.toString(16).padStart(2, "0")).join("");
  if (hash !== digest) throw new Error("Report changed. Preview it again.");
  const doc = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
  const rows: LocalReportRow[] = [];
  if (format === "bandit") {
    if (!Array.isArray(doc.results) || doc.results.length > 200) throw new Error("Invalid report.");
    const levels: Record<string, LocalReportRow["severity"]> = { HIGH: "high", MEDIUM: "medium", LOW: "low", UNDEFINED: "informational" };
    for (const item of doc.results) {
      if (!item || typeof item.test_id !== "string" || !/^B\d{3}$/.test(item.test_id) ||
          !Object.hasOwn(levels, item.issue_severity) || !Number.isSafeInteger(item.line_number) ||
          item.line_number < 1 || item.line_number > 2147483647) throw new Error("Invalid report metadata.");
      rows.push({ rule: item.test_id, severity: levels[item.issue_severity], line: item.line_number });
    }
  } else {
    if (doc.version !== "2.1.0" || !Array.isArray(doc.runs) || !doc.runs.length || doc.runs.length > 5) throw new Error("Invalid report.");
    const levels: Record<string, LocalReportRow["severity"]> = { error: "high", warning: "medium", note: "informational", none: "informational" };
    for (const run of doc.runs) {
      if (!run || !Array.isArray(run.results ?? [])) throw new Error("Invalid report.");
      const rules = run.tool?.driver?.rules ?? [];
      for (const item of run.results ?? []) {
        const rule = item?.ruleId ?? (Number.isSafeInteger(item?.ruleIndex) && item.ruleIndex >= 0 ? rules[item.ruleIndex]?.id : undefined);
        const level = item?.level ?? "none";
        if (typeof rule !== "string" || !/^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,79}$/.test(rule) ||
            !Object.hasOwn(levels, level)) throw new Error("Invalid report metadata.");
        rows.push({ rule, severity: levels[level] });
        if (rows.length > 200) throw new Error("Report exceeds the review limit.");
      }
    }
  }
  if (rows.length !== count) throw new Error("Report count differs from the validated preview.");
  return rows;
}
