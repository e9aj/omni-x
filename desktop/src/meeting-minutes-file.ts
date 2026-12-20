import { extractMeetingMinutes, renderReviewedMeetingMinutes, type MinuteItem, type MinuteKind } from "./meeting-minutes";

export const MEETING_MINUTES_FILE_LIMIT = 128 * 1024;
const FORMAT = "omnix-reviewed-meeting-minutes-v1";
const STATUS = "owner-reviewed-unverified";
const kinds: MinuteKind[] = ["decision", "action", "question"];
const safe = (value: unknown, max: number): value is string => typeof value === "string" &&
  !!value.trim() && value.length <= max && !/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u.test(value);

/** Export only explicitly reviewed text and line hints, never the transcript. */
export function buildMeetingMinutesExport(title: string, items: MinuteItem[], source: string, current: string): string {
  renderReviewedMeetingMinutes(title, items, source, current);
  if (!safe(title, 100)) throw new Error("The minutes title is invalid for export.");
  const original = extractMeetingMinutes(source);
  if (original.omitted) throw new Error("The transcript contains omitted items. Resolve them before exporting.");
  const selected = items.filter(item => item.reviewed);
  const seen = new Set<number>();
  const entries = selected.map(item => {
    const match = original.items.find(row => row.line === item.line && row.kind === item.kind && row.source === item.source);
    if (!match || seen.has(item.line) || !safe(item.text, 500)) throw new Error("A reviewed minutes item is invalid.");
    seen.add(item.line);
    return { kind: item.kind, source_line: item.line, text: item.text.trim() };
  });
  const json = JSON.stringify({ format: FORMAT, status: STATUS, title: title.trim(), items: entries }, null, 2);
  if (new TextEncoder().encode(json).byteLength > MEETING_MINUTES_FILE_LIMIT) throw new Error("The minutes export exceeds the local limit.");
  return json;
}

/** Line numbers are hints only. Restored items always require fresh review. */
export function parseMeetingMinutesFile(text: string, transcript: string): { title: string; items: MinuteItem[] } {
  if (typeof text !== "string" || new TextEncoder().encode(text).byteLength > MEETING_MINUTES_FILE_LIMIT || !transcript.trim()) {
    throw new Error("Choose a bounded minutes file and a current transcript.");
  }
  let parsed: unknown;
  try { parsed = JSON.parse(text); } catch { throw new Error("The minutes file is not valid JSON."); }
  if (JSON.stringify(parsed, null, 2) !== text.replace(/\r\n/g, "\n").trimEnd() ||
      !parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Choose an unchanged OMNI-X minutes JSON export.");
  const root = parsed as Record<string, unknown>;
  if (Object.keys(root).sort().join(",") !== "format,items,status,title" || root.format !== FORMAT || root.status !== STATUS ||
      !safe(root.title, 100) || !Array.isArray(root.items) || root.items.length < 1 || root.items.length > 36) {
    throw new Error("This is not a supported OMNI-X minutes export.");
  }
  const extracted = extractMeetingMinutes(transcript);
  if (extracted.omitted) throw new Error("The current transcript has omitted items. Review it afresh.");
  const seen = new Set<number>();
  const items: MinuteItem[] = root.items.map((raw: unknown) => {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid exported minutes item.");
    const item = raw as Record<string, unknown>;
    if (Object.keys(item).sort().join(",") !== "kind,source_line,text" ||
        !kinds.includes(item.kind as MinuteKind) || !Number.isSafeInteger(item.source_line) ||
        typeof item.source_line !== "number" || item.source_line < 1 || seen.has(item.source_line) || !safe(item.text, 500)) {
      throw new Error("An exported minutes item has invalid or duplicate fields.");
    }
    const original = extracted.items.find(row => row.line === item.source_line && row.kind === item.kind);
    if (!original) throw new Error("A saved line cannot be matched to the current transcript.");
    seen.add(item.source_line);
    return { ...original, text: item.text, reviewed: false };
  });
  return { title: root.title, items };
}
