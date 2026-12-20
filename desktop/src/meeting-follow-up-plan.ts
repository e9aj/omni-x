import { buildMeetingActionExport, type MeetingAction } from "./meeting-action-register";

export const FOLLOW_UP_STATES = ["open", "blocked", "done", "unknown"] as const;
export type FollowUpState = typeof FOLLOW_UP_STATES[number];
export type FollowUpStatus = { line: number; state: FollowUpState };
export type FollowUpBucket = "date_passed" | "today" | "upcoming" | "unscheduled" | "done";

export function validFollowUpDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value < "1900-01-01") return false;
  const date = new Date(value + "T00:00:00Z");
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

/** Compare calendar dates without timezone or daylight-saving conversion. */
export function followUpBucket(due: string, state: FollowUpState, asOf: string): FollowUpBucket {
  if (!validFollowUpDate(asOf) || (due && !validFollowUpDate(due)) || !FOLLOW_UP_STATES.includes(state)) {
    throw new Error("Choose valid calendar dates and an explicit action status.");
  }
  if (state === "done") return "done";
  if (!due) return "unscheduled";
  return due < asOf ? "date_passed" : due === asOf ? "today" : "upcoming";
}

const BUCKETS: Array<[FollowUpBucket, string]> = [
  ["date_passed", "Due date passed"], ["today", "Due on review date"], ["upcoming", "Upcoming"],
  ["unscheduled", "No due date"], ["done", "Marked complete"],
];
function escapeText(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

/** Produce a bounded unsent plan from reviewed actions and explicit owner status choices. */
export function prepareMeetingFollowUpPlan(items: MeetingAction[], source: string, current: string,
  statuses: FollowUpStatus[], asOf: string): string {
  // Validate that each reviewed action still refers to its original extracted source line.
  buildMeetingActionExport(items, source, current);
  if (!validFollowUpDate(asOf)) throw new Error("Choose a valid review date.");
  const selected = items.filter(item => item.reviewed);
  if (statuses.length !== selected.length || new Set(statuses.map(item => item.line)).size !== statuses.length ||
      statuses.some(item => !Number.isSafeInteger(item.line) || !FOLLOW_UP_STATES.includes(item.state) ||
        !selected.some(action => action.line === item.line))) {
    throw new Error("Choose a current status for every reviewed action.");
  }
  const entries = selected.map(item => {
    const status = statuses.find(entry => entry.line === item.line);
    if (!status) throw new Error("Choose a current status for every reviewed action.");
    return { item, state: status.state, bucket: followUpBucket(item.due, status.state, asOf) };
  });
  const lines = ["# Meeting follow-up plan", "", `Review date: ${asOf}`, "",
    "Local draft. Statuses are owner-reported and unverified. No tasks have been created or sent.", ""];
  for (const [bucket, label] of BUCKETS) {
    const group = entries.filter(entry => entry.bucket === bucket);
    if (!group.length) continue;
    lines.push(`## ${label}`, "", ...group.map(({ item, state }) =>
      `- ${escapeText(item.action.trim())} · Owner: ${escapeText(item.owner.trim() || "Unspecified")} · Due: ${item.due || "Unspecified"} · Status: ${state} · Transcript line ${item.line}`), "");
  }
  return lines.join("\n").trimEnd() + "\n";
}
