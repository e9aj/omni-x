import { extractMeetingActionRegister, validMeetingAction, type MeetingAction } from "./meeting-action-register";

export const MEETING_ACTION_FILE_LIMIT = 32_768;

/** Reopen only the portable format produced by the reviewed-action exporter. */
export function parseMeetingActionFile(text: string, transcript: string): MeetingAction[] {
  if (typeof text !== "string" || text.length > MEETING_ACTION_FILE_LIMIT || !transcript.trim()) {
    throw new Error("Choose a bounded action JSON file and a current transcript.");
  }
  let parsed: unknown;
  try { parsed = JSON.parse(text); } catch { throw new Error("The action file is not valid JSON."); }
  // The exporter uses this representation. Requiring it also rejects duplicate
  // JSON keys, which JSON.parse alone would silently discard.
  if (JSON.stringify(parsed, null, 2) !== text.replace(/\r\n/g, "\n").trimEnd()) {
    throw new Error("Choose an unchanged OMNI-X action JSON export.");
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Invalid action file.");
  const root = parsed as Record<string, unknown>;
  if (Object.keys(root).sort().join(",") !== "actions,format,status" ||
      root.format !== "omnix-reviewed-meeting-actions-v1" || root.status !== "owner-reviewed-unverified" ||
      !Array.isArray(root.actions) || root.actions.length < 1 || root.actions.length > 12) {
    throw new Error("This is not a supported OMNI-X action export.");
  }
  const extracted = extractMeetingActionRegister(transcript);
  if (extracted.omitted) throw new Error("The current transcript has omitted actions. Resolve them before reopening an export.");
  const seen = new Set<number>();
  const safe = (value: unknown, max: number): value is string => typeof value === "string" &&
    value.length <= max && !/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u.test(value);
  return root.actions.map((raw: unknown) => {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid exported action.");
    const action = raw as Record<string, unknown>;
    if (Object.keys(action).sort().join(",") !== "action,due,owner,source_line" ||
        !Number.isSafeInteger(action.source_line) || typeof action.source_line !== "number" ||
        action.source_line < 1 || seen.has(action.source_line) || !safe(action.action, 500) ||
        (action.owner !== null && !safe(action.owner, 100)) || (action.due !== null && !safe(action.due, 10))) {
      throw new Error("An exported action has invalid or duplicate fields.");
    }
    const original = extracted.items.find(item => item.line === action.source_line);
    if (!original) throw new Error("An exported source line is unavailable in the current transcript.");
    seen.add(action.source_line);
    const item = { ...original, action: action.action, owner: action.owner ?? "", due: action.due ?? "", reviewed: false };
    if (!validMeetingAction(item)) throw new Error("An exported action or due date is invalid.");
    return item;
  });
}
