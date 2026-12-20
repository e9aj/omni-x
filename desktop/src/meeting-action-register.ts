export type MeetingAction = {
  line: number; source: string; action: string; owner: string; due: string; reviewed: boolean;
};

export function validMeetingAction(item: MeetingAction): boolean {
  const clean = (value: string, max: number) => typeof value === "string" && value.length <= max && !/[\u0000-\u001f\u007f]/u.test(value);
  if (!clean(item.action, 500) || !item.action.trim() || !clean(item.owner, 100) || !clean(item.due, 10)) return false;
  if (!item.due) return true;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(item.due) || item.due < "1900-01-01") return false;
  const date = new Date(item.due + "T00:00:00Z");
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === item.due;
}

export function extractMeetingActionRegister(transcript: string): { items: MeetingAction[]; omitted: number } {
  if (typeof transcript !== "string" || transcript.length > 20_000) throw new Error("Transcript exceeds the local review limit.");
  const items: MeetingAction[] = [];
  let section = false, omitted = 0;
  transcript.replace(/\r\n?/g, "\n").split("\n").forEach((raw, index) => {
    const line = raw.trim();
    if (/^#{0,3}\s*actions?(?: items)?\s*:?\s*$/i.test(line)) { section = true; return; }
    const labelled = /^action\s*:\s*(.+)$/i.exec(line);
    const bullet = section ? /^\s*(?:[-*•]|\d+[.)])\s+(.+)$/.exec(raw) : null;
    if (section && line && !labelled && !bullet) section = false;
    const body = labelled?.[1] ?? bullet?.[1];
    if (!body) return;
    if (items.length >= 12 || line.length > 1000 || /[\u0000-\u001f\u007f]/u.test(line)) { ++omitted; return; }
    const parts = body.split(/\s+\|\s+/);
    let action = parts.shift()!.trim(), owner = "", due = "";
    for (const part of parts) {
      const o = /^owner\s*:\s*(.*)$/i.exec(part);
      const d = /^due\s*:\s*(.*)$/i.exec(part);
      if (o && !owner) owner = o[1].trim();
      else if (d && !due) due = d[1].trim();
      else action += " | " + part;
    }
    if (!action || action.length > 500 || owner.length > 100 || due.length > 10) { ++omitted; return; }
    items.push({ line: index + 1, source: line, action, owner, due, reviewed: false });
  });
  return { items, omitted };
}

export function reviewedMeetingActions(items: MeetingAction[], source: string, current: string): MeetingAction[] {
  if (!source || source !== current || items.length > 12) throw new Error("The transcript changed. Extract actions again.");
  const selected = items.filter((item) => item.reviewed);
  if (!selected.length || selected.some((item) => !validMeetingAction(item))) throw new Error("Review at least one valid action.");
  return selected;
}

/** Preview which action reviews can survive a changed transcript. */
export function previewMeetingActionReconciliation(previous: MeetingAction[], previousSource: string, currentSource: string) {
  const before = extractMeetingActionRegister(previousSource);
  const after = extractMeetingActionRegister(currentSource);
  if (previous.length > 12) throw new Error("The previous action review is invalid.");
  const countSources = (items: MeetingAction[]) => {
    const counts = new Map<string, number>();
    for (const item of items) counts.set(item.source, (counts.get(item.source) ?? 0) + 1);
    return counts;
  };
  const oldCounts = countSources(before.items), newCounts = countSources(after.items);
  const originals = new Map(before.items.map((item) => [item.line, item]));
  const edits = new Map<number, MeetingAction>();
  const duplicateLines = new Set<number>();
  for (const item of previous) {
    if (edits.has(item.line)) duplicateLines.add(item.line);
    edits.set(item.line, item);
  }
  const bySource = new Map(before.items.map((item) => [item.source, item]));
  const carried = new Set<number>();
  const items = after.items.map((item) => {
    const original = bySource.get(item.source);
    // An omitted or repeated line prevents proving that a review belongs here.
    if (before.omitted || after.omitted || oldCounts.get(item.source) !== 1 ||
        newCounts.get(item.source) !== 1 || !original || duplicateLines.has(original.line)) return item;
    const edit = edits.get(original.line);
    if (!edit || originals.get(edit.line)?.source !== edit.source || edit.source !== item.source ||
        !validMeetingAction(edit) || typeof edit.reviewed !== "boolean") return item;
    carried.add(edit.line);
    return { ...item, action: edit.action, owner: edit.owner, due: edit.due, reviewed: edit.reviewed };
  });
  const discarded = previous.filter((item) => {
    if (carried.has(item.line)) return false;
    const original = originals.get(item.line);
    return item.reviewed || !original || item.action !== original.action ||
      item.owner !== original.owner || item.due !== original.due;
  });
  const retained = items.filter((item) => item.reviewed).length;
  return { items, omitted: after.omitted, retained,
    reset: Math.max(0, previous.filter((item) => item.reviewed).length - retained), discarded };
}

function markdownText(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

export function renderMeetingActionRegister(items: MeetingAction[]): string {
  if (!items.length || items.length > 12 || items.some((item) => !item.reviewed || !validMeetingAction(item) || !Number.isSafeInteger(item.line) || item.line < 1)) {
    throw new Error("Review the selected actions before preparing a draft.");
  }
  return ["## Reviewed meeting action register", "",
    "These actions are derived from an untrusted transcript and owner edits. Owners and dates are unverified. No task was created or sent.",
    "", ...items.map((item) => `- ${markdownText(item.action.trim())} · Owner: ${markdownText(item.owner.trim() || "Unspecified")} · Due: ${item.due || "Unspecified"} · Source line ${item.line}`),
  ].join("\n");
}

export function meetingActionTaskDraft(item: MeetingAction): string {
  if (!item.reviewed || !validMeetingAction(item) || !Number.isSafeInteger(item.line) || item.line < 1) throw new Error("Review the action first.");
  return JSON.stringify({ action: item.action.trim(), owner: item.owner.trim() || null, due: item.due || null, transcript_line: item.line });
}
export function meetingActionExportSignature(items: MeetingAction[], source: string, current: string): string {
  return JSON.stringify([items, source, current]);
}

/** Export only reviewed fields. Source lines and the full transcript remain local. */
export function buildMeetingActionExport(items: MeetingAction[], source: string, current: string): string {
  const selected = reviewedMeetingActions(items, source, current);
  const originals = extractMeetingActionRegister(source).items;
  const seen = new Set<number>();
  const actions = selected.map(item => {
    const original = originals.find(candidate => candidate.line === item.line);
    if (!original || original.source !== item.source || seen.has(item.line) || !Number.isSafeInteger(item.line)) {
      throw new Error("An action no longer matches its source line. Review it again.");
    }
    seen.add(item.line);
    return { action: item.action.trim(), owner: item.owner.trim() || null, due: item.due || null, source_line: item.line };
  });
  return JSON.stringify({ format: "omnix-reviewed-meeting-actions-v1",
    status: "owner-reviewed-unverified", actions }, null, 2) + "\n";
}
