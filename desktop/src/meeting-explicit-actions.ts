export function extractExplicitMeetingActions(transcript: string): string[] {
  if (typeof transcript !== "string" || transcript.length > 20_000) return [];
  const actions: string[] = [];
  const seen = new Set<string>();
  let inActionsSection = false;
  for (const rawLine of transcript.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (/^#{0,3}\s*(?:action items|actions)\s*:?\s*$/i.test(line)) { inActionsSection = true; continue; }
    if (inActionsSection && /^#{1,3}\s+/.test(line)) { inActionsSection = false; }
    const labelled = /^action\s*:\s*(.+)$/i.exec(line);
    const listed = inActionsSection ? /^\s*(?:[-*•]|\d+[.)])\s+(.+)$/.exec(rawLine) : null;
    if (inActionsSection && line && !listed && !labelled) inActionsSection = false;
    const candidate = (labelled?.[1] ?? listed?.[1] ?? "").trim();
    if (!candidate || candidate.length > 500) continue;
    const key = candidate.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    actions.push(candidate);
    if (actions.length >= 12) break;
  }
  return actions;
}
