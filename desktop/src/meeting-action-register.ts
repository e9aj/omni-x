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
