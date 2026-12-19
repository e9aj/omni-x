import { extractMeetingMinutes, renderReviewedMeetingMinutes, type MinuteItem, type MinuteKind } from "./meeting-minutes";

const WRAPPER = "This is a user-edited local artefact. Review its contents before reuse.";
const labels: Record<string, MinuteKind> = { Decisions: "decision", Actions: "action", "Open questions": "question" };

function decode(value: string): string {
  return value.replace(/\\([\\`*_{}\[\]()#+\-.!|])/g, "$1")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
}

/** Restore only canonical minutes. Referenced lines are suggestions requiring fresh owner review. */
export function parseMeetingMinutesRestore(content: string, transcript: string): { title: string; items: MinuteItem[] } {
  if (typeof content !== "string" || content.length > 50_000 || !transcript.trim()) {
    throw new Error("Choose a bounded meeting minutes note and a current transcript.");
  }
  const extracted = extractMeetingMinutes(transcript);
  const wrapper = /^(# [^\n]+)\n\nThis is a user-edited local artefact\. Review its contents before reuse\.\n\n/.exec(content);
  const body = wrapper ? content.slice(wrapper[0].length) : content;
  const lines = body.split("\n");
  if (!lines[0]?.startsWith("# ")) throw new Error("This is not a canonical OMNI-X meeting minutes note.");
  const title = decode(lines[0].slice(2));
  const items: MinuteItem[] = [];
  let kind: MinuteKind | undefined;
  const seen = new Set<number>();
  for (const line of lines.slice(1)) {
    if (line.startsWith("## ")) { kind = labels[line.slice(3)]; continue; }
    if (!line.startsWith("- ")) continue;
    const match = /^- (.+) · Transcript line ([1-9]\d*)$/.exec(line);
    const number = match ? Number(match[2]) : 0;
    const original = extracted.items.find((item) => item.line === number && item.kind === kind);
    if (!match || !kind || !original || seen.has(number)) {
      throw new Error("A saved line cannot be matched to the current transcript. Review the transcript afresh.");
    }
    seen.add(number);
    items.push({ ...original, text: decode(match[1]), reviewed: false });
  }
  const canonical = renderReviewedMeetingMinutes(title, items.map((item) => ({ ...item, reviewed: true })), transcript, transcript);
  const expected = wrapper
    ? `# ${title.replace(/[\r\n#]+/g, " ").trim().slice(0, 100)}\n\n${WRAPPER}\n\n${canonical}`
    : canonical;
  if (expected !== content) throw new Error("This note is not an unchanged OMNI-X meeting minutes snapshot.");
  return { title, items };
}

export type MeetingMinutesRestorePreview = { path: string; content: string; transcript: string; title: string; items: MinuteItem[] };

export async function previewMeetingMinutesRestore(path: string, transcript: string, read: (path: string) => Promise<unknown>,
  current: () => boolean = () => true): Promise<MeetingMinutesRestorePreview> {
  if (!path || path !== path.trim() || path.length > 400 || !path.toLowerCase().endsWith(".md") ||
      /[\\<>:"|?*\u0000-\u001f\u007f]/u.test(path) || path.split("/").some((part) => !part || part === "." || part === "..") ||
      ["attachments", ".history"].includes(path.split("/")[0].toLowerCase())) throw new Error("Enter a valid relative Brain Markdown path.");
  if (!current()) throw new Error("The transcript or path changed.");
  const value = await read(path);
  if (!current()) throw new Error("The transcript or path changed.");
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("The Brain note could not be verified.");
  const note = value as Record<string, unknown>;
  if (note.path !== path || typeof note.content !== "string") throw new Error("The Brain note could not be verified.");
  return { path, content: note.content, transcript, ...parseMeetingMinutesRestore(note.content, transcript) };
}

export async function restoreReviewedMeetingMinutes(preview: MeetingMinutesRestorePreview, path: string, transcript: string,
  read: (path: string) => Promise<unknown>, current: () => boolean = () => true) {
  if (preview.path !== path || preview.transcript !== transcript) throw new Error("The transcript or path changed. Preview again.");
  const fresh = await previewMeetingMinutesRestore(path, transcript, read, current);
  if (fresh.content !== preview.content || JSON.stringify(fresh.items) !== JSON.stringify(preview.items) || fresh.title !== preview.title) {
    throw new Error("The saved minutes changed. Preview them again.");
  }
  return { title: fresh.title, items: fresh.items };
}
