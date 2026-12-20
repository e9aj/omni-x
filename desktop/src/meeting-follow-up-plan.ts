import { buildMeetingActionExport, previewMeetingActionReconciliation, type MeetingAction } from "./meeting-action-register";

export const FOLLOW_UP_STATES = ["open", "blocked", "done", "unknown"] as const;
export type FollowUpState = typeof FOLLOW_UP_STATES[number];
export type FollowUpStatus = { line: number; state: FollowUpState };
export type FollowUpCarry = FollowUpStatus & { previousLine: number; action: string; owner: string; due: string };

/** Suggest choices for review only when the source line and reviewed metadata still match. */
export function previewFollowUpCarry(previous: { items: MeetingAction[]; source: string; statuses: FollowUpStatus[] },
  items: MeetingAction[], source: string, current: string): { candidates: FollowUpCarry[]; reset: number } {
  if (!source || source !== current) throw new Error("Review the current transcript first.");
  buildMeetingActionExport(previous.items, previous.source, previous.source);
  buildMeetingActionExport(items, source, current);
  const prior = previous.items.filter(item => item.reviewed);
  if (previous.statuses.length > prior.length || new Set(previous.statuses.map(item => item.line)).size !== previous.statuses.length ||
      previous.statuses.some(status => !Number.isSafeInteger(status.line) || !FOLLOW_UP_STATES.includes(status.state) ||
        !prior.some(item => item.line === status.line))) throw new Error("The previous status choices are invalid.");
  const reconciled = previewMeetingActionReconciliation(previous.items, previous.source, source).items;
  const candidates: FollowUpCarry[] = [];
  for (const item of items.filter(entry => entry.reviewed)) {
    const match = reconciled.find(entry => entry.line === item.line && entry.source === item.source && entry.reviewed &&
      entry.action === item.action && entry.owner === item.owner && entry.due === item.due);
    if (!match) continue;
    const old = prior.find(entry => entry.source === match.source);
    const status = old && previous.statuses.find(entry => entry.line === old.line);
    if (old && status) candidates.push({ line: item.line, previousLine: old.line, state: status.state,
      action: item.action, owner: item.owner, due: item.due });
  }
  return { candidates, reset: previous.statuses.length - candidates.length };
}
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

/** Summarise only explicit status choices; untriaged actions stay separate. */
export function summariseFollowUpTriage(items: MeetingAction[], statuses: FollowUpStatus[], asOf: string) {
  if (!validFollowUpDate(asOf)) throw new Error("Choose a valid review date.");
  const selected = items.filter(item => item.reviewed);
  if (new Set(selected.map(item => item.line)).size !== selected.length ||
      new Set(statuses.map(item => item.line)).size !== statuses.length ||
      statuses.some(status => !selected.some(item => item.line === status.line) || !FOLLOW_UP_STATES.includes(status.state))) {
    throw new Error("Review the action status choices again.");
  }
  const counts: Record<FollowUpBucket, number> = { date_passed: 0, today: 0, upcoming: 0, unscheduled: 0, done: 0 };
  for (const status of statuses) {
    const item = selected.find(action => action.line === status.line)!;
    counts[followUpBucket(item.due, status.state, asOf)]++;
  }
  return { counts, untriaged: selected.length - statuses.length };
}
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
