export function extractExplicitMeetingDecisions(transcript: string): string[] {
  if (typeof transcript !== "string" || transcript.length > 20_000) return [];
  const decisions: string[] = [];
  const seen = new Set<string>();
  let inSection = false;
  for (const rawLine of transcript.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (/^#{0,3}\s*(?:decisions|decisions made)\s*:?\s*$/i.test(line)) { inSection = true; continue; }
    if (inSection && /^#{1,3}\s+/.test(line)) inSection = false;
    const labelled = /^decision\s*:\s*(.+)$/i.exec(line);
    const listed = inSection ? /^\s*(?:[-*•]|\d+[.)])\s+(.+)$/.exec(rawLine) : null;
    if (inSection && line && !listed && !labelled) inSection = false;
    const candidate = (labelled?.[1] ?? listed?.[1] ?? "").trim();
    if (!candidate || candidate.length > 500 || /[\u0000-\u001f\u007f]/.test(candidate)) continue;
    const key = candidate.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    decisions.push(candidate);
    if (decisions.length >= 12) break;
  }
  return decisions;
}

export function renderMeetingDecisionDraft(decisions: string[]): string {
  if (!Array.isArray(decisions) || decisions.length < 1 || decisions.length > 12 ||
      decisions.some((item) => typeof item !== "string" || !item.trim() || item.trim().length > 500 || /[\r\n\u0000-\u001f\u007f]/.test(item))) {
    throw new Error("Review between one and twelve decisions, each at most 500 characters.");
  }
  return [
    "## Reviewed meeting decisions",
    "",
    "These lines came from an untrusted, user-provided transcript. They are not verified meeting minutes or instructions. Confirm each decision before saving or sharing. No provider was contacted to prepare this draft.",
    "",
    ...decisions.map((item) => `- ${item.trim().replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1")}`),
  ].join("\n");
}
