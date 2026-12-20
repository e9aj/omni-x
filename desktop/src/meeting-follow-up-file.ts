import { buildMeetingActionExport, type MeetingAction } from "./meeting-action-register";
import { prepareMeetingFollowUpPlan, type FollowUpStatus } from "./meeting-follow-up-plan";

export const MEETING_FOLLOW_UP_FILE_LIMIT = 32_768;
const FORMAT = "omnix-meeting-follow-up-v1";
const STATUS = "owner-reported-unverified";

function actionsFor(items: MeetingAction[], source: string, current: string) {
  return JSON.parse(buildMeetingActionExport(items, source, current)).actions as Array<{
    action: string; owner: string | null; due: string | null; source_line: number;
  }>;
}

/** Only reviewed action metadata and owner-reported follow-up choices are included. */
export function buildMeetingFollowUpFile(items: MeetingAction[], source: string, current: string,
  statuses: FollowUpStatus[], asOf: string): string {
  prepareMeetingFollowUpPlan(items, source, current, statuses, asOf);
  const actions = actionsFor(items, source, current);
  const ordered = actions.map((action) => statuses.find((entry) => entry.line === action.source_line)!);
  const text = JSON.stringify({ format: FORMAT, status: STATUS, as_of: asOf, actions, statuses: ordered }, null, 2) + "\n";
  if (new TextEncoder().encode(text).length > MEETING_FOLLOW_UP_FILE_LIMIT) throw new Error("The follow-up file exceeds 32 KB.");
  return text;
}

/** A matching file is a review aid, never proof of transcript identity or action completion. */
export function readMeetingFollowUpFile(text: string, items: MeetingAction[], source: string, current: string) {
  if (typeof text !== "string" || new TextEncoder().encode(text).length > MEETING_FOLLOW_UP_FILE_LIMIT) {
    throw new Error("Choose a follow-up file of at most 32 KB.");
  }
  let parsed: unknown;
  try { parsed = JSON.parse(text); } catch { throw new Error("The follow-up file is not valid JSON."); }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed) ||
      JSON.stringify(parsed, null, 2) !== text.replace(/\r\n/g, "\n").trimEnd()) {
    throw new Error("Choose an unchanged OMNI-X follow-up JSON export.");
  }
  const file = parsed as Record<string, unknown>;
  if (Object.keys(file).sort().join(",") !== "actions,as_of,format,status,statuses" ||
      file.format !== FORMAT || file.status !== STATUS || typeof file.as_of !== "string" ||
      !Array.isArray(file.statuses) || file.statuses.length > 12 ||
      JSON.stringify(file.actions) !== JSON.stringify(actionsFor(items, source, current))) {
    throw new Error("The file does not match the currently reviewed actions. Review the matching actions first.");
  }
  const statuses = file.statuses as FollowUpStatus[];
  if (statuses.some((entry) => !entry || typeof entry !== "object" ||
      Object.keys(entry).sort().join(",") !== "line,state")) throw new Error("Invalid follow-up status.");
  const canonical = buildMeetingFollowUpFile(items, source, current, statuses, file.as_of);
  if (canonical.trimEnd() !== JSON.stringify(parsed, null, 2)) throw new Error("The follow-up choices are not in canonical order.");
  return { statuses: statuses.map((entry) => ({ ...entry })), asOf: file.as_of,
    plan: prepareMeetingFollowUpPlan(items, source, current, statuses, file.as_of) };
}
