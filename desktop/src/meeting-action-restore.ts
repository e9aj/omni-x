import { extractMeetingActionRegister, renderMeetingActionRegister, type MeetingAction } from "./meeting-action-register";

const WRAPPER = "This is a user-edited local artefact. Review its contents before reuse.";

function decode(value: string): string {
  return value.replace(/\\([\\`*_{}\[\]()#+\-.!|])/g, "$1")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
}

/** Accept only the unchanged canonical register. Source lines are suggestions, never proof. */
export function parseMeetingActionRestore(content: string, transcript: string): MeetingAction[] {
  if (typeof content !== "string" || content.length > 50_000 || !transcript.trim()) {
    throw new Error("Choose a bounded action register and a current transcript.");
  }
  const extracted = extractMeetingActionRegister(transcript);
  const wrapper = /^(# [^\r\n#]{1,100})\n\nThis is a user-edited local artefact\. Review its contents before reuse\.\n\n/.exec(content);
  const body = wrapper ? content.slice(wrapper[0].length, -1) : content;
  if (!body.startsWith("## Reviewed meeting action register\n\n")) {
    throw new Error("This note is not a canonical OMNI-X meeting action register.");
  }
  const seen = new Set<number>();
  const items: MeetingAction[] = [];
  for (const line of body.split("\n").slice(4)) {
    const match = /^- (.+) · Owner: (.+) · Due: (.+) · Source line ([1-9]\d*)$/.exec(line);
    if (!match || match[1].includes(" · Owner: ") || match[2].includes(" · Due: ") || match[3].includes(" · Source line ")) {
      throw new Error("An action entry is ambiguous or invalid. Review the transcript afresh.");
    }
    const number = Number(match[4]);
    const original = extracted.items.find(item => item.line === number);
    if (!Number.isSafeInteger(number) || !original || seen.has(number)) {
      throw new Error("A saved source line cannot be matched to the current transcript.");
    }
    seen.add(number);
    items.push({ ...original, action: decode(match[1]), owner: match[2] === "Unspecified" ? "" : decode(match[2]),
      due: match[3] === "Unspecified" ? "" : match[3], reviewed: false });
  }
  const canonical = renderMeetingActionRegister(items.map(item => ({ ...item, reviewed: true })));
  const expected = wrapper ? wrapper[1] + "\n\n" + WRAPPER + "\n\n" + canonical + "\n" : canonical;
  if (content !== expected) throw new Error("This note is not an unchanged OMNI-X meeting action register.");
  return items;
}

export type MeetingActionRestorePreview = { path: string; content: string; transcript: string; items: MeetingAction[] };

export async function previewMeetingActionRestore(path: string, transcript: string, read: (path: string) => Promise<unknown>,
  current: () => boolean = () => true): Promise<MeetingActionRestorePreview> {
  if (!path || path !== path.trim() || path.length > 400 || !path.toLowerCase().endsWith(".md") ||
      /[\\<>:"|?*\u0000-\u001f\u007f]/u.test(path) || path.split("/").some(part => !part || part === "." || part === "..") ||
      ["attachments", ".history"].includes(path.split("/")[0].toLowerCase())) throw new Error("Enter a valid relative Brain Markdown path.");
  if (!current()) throw new Error("The transcript or path changed.");
  const value = await read(path);
  if (!current()) throw new Error("The transcript or path changed.");
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("The Brain note could not be verified.");
  const note = value as Record<string, unknown>;
  if (note.path !== path || typeof note.content !== "string") throw new Error("The Brain note could not be verified.");
  return { path, content: note.content, transcript, items: parseMeetingActionRestore(note.content, transcript) };
}

export async function restoreReviewedMeetingActions(preview: MeetingActionRestorePreview, path: string, transcript: string,
  read: (path: string) => Promise<unknown>, current: () => boolean = () => true) {
  if (preview.path !== path || preview.transcript !== transcript) throw new Error("The transcript or path changed. Preview again.");
  const fresh = await previewMeetingActionRestore(path, transcript, read, current);
  if (fresh.content !== preview.content || JSON.stringify(fresh.items) !== JSON.stringify(preview.items)) {
    throw new Error("The saved action register changed. Preview it again.");
  }
  return fresh.items;
}
