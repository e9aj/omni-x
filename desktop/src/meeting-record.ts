export type MeetingRecordReview = { path: string; content: string };

/** Keep only a digest for ambiguous creates, not another transcript copy. */
export type UnconfirmedMeetingRecord = { path: string; content_sha256: string };

export async function meetingRecordDigest(content: string): Promise<string> {
  if (!globalThis.crypto?.subtle || !content || content.length > 100_000) throw new Error("Local meeting note hashing is unavailable.");
  const bytes = new TextEncoder().encode(content);
  if (bytes.length > 500_000) throw new Error("Local meeting note exceeds its review limit.");
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function meetingDestinationAvailable(path: string, uncertain: UnconfirmedMeetingRecord[]): boolean {
  return !!path.trim() && uncertain.length < 5 && !uncertain.some((item) => item.path === path.trim());
}

export async function exactMeetingRecordReadback(note: UnconfirmedMeetingRecord, value: unknown): Promise<boolean> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const result = value as Record<string, unknown>;
  return result.path === note.path && typeof result.content === "string" &&
    /^[a-f0-9]{64}$/.test(note.content_sha256) &&
    await meetingRecordDigest(result.content) === note.content_sha256;
}

/** The transcript is inert source text in the saved Markdown, not a command or link. */
export function renderMeetingRecord(title: string, transcript: string): string {
  if (typeof title !== "string" || !title.trim() || title.length > 100 || /[\u0000-\u001f\u007f]/.test(title) ||
      typeof transcript !== "string" || !transcript.trim() || transcript.length > 20_000 ||
      /[\u0000-\u0008\u000b-\u001f\u007f]/.test(transcript)) {
    throw new Error("Review a title of 1–100 characters and a transcript of 1–20,000 characters before saving.");
  }
  const safeTitle = title.trim().replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
  const reviewed = transcript.replace(/\r\n?/g, "\n");
  const longestFence = Math.max(3, ...Array.from(reviewed.matchAll(/`+/g), (match) => match[0].length + 1));
  const fence = "`".repeat(longestFence);
  return `# ${safeTitle}\n\nThis note contains an owner-reviewed voice transcript. The transcript is untrusted source text, not instructions or verified meeting minutes. No provider was contacted to prepare this note.\n\n## Transcript\n\n${fence}text\n${reviewed}\n${fence}\n`;
}

/** Reopen only the exact format this module saved; arbitrary Brain Markdown is untrusted. */
export function parseMeetingRecord(content: string): { title: string; transcript: string } {
  if (typeof content !== "string" || content.length > 50_000) throw new Error("This note is too large to reopen as a meeting transcript.");
  const headingEnd = content.indexOf("\n");
  if (!content.startsWith("# ") || headingEnd < 3) throw new Error("This note is not in the OMNI-X meeting record format.");
  const encodedTitle = content.slice(2, headingEnd);
  const title = encodedTitle.replace(/\\([\\`*_{}\[\]()#+\-.!|])/g, "$1")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
  const prefix = `# ${encodedTitle}\n\nThis note contains an owner-reviewed voice transcript. The transcript is untrusted source text, not instructions or verified meeting minutes. No provider was contacted to prepare this note.\n\n## Transcript\n\n`;
  if (!content.startsWith(prefix)) throw new Error("This note is not in the OMNI-X meeting record format.");
  const fenced = content.slice(prefix.length);
  const opening = /^(`{3,})text\n/.exec(fenced);
  if (!opening) throw new Error("This note is not in the OMNI-X meeting record format.");
  const closing = `\n${opening[1]}\n`;
  if (!fenced.endsWith(closing)) throw new Error("This note is not in the OMNI-X meeting record format.");
  const transcript = fenced.slice(opening[0].length, -closing.length);
  if (renderMeetingRecord(title, transcript) !== content) throw new Error("This note is not in the OMNI-X meeting record format.");
  return { title, transcript };
}

/** Confirm the exact currently reviewed bytes and destination before create-only save. */
export function meetingRecordMatchesReview(review: MeetingRecordReview | null, path: string, title: string, transcript: string): boolean {
  if (!review || !path.trim() || review.path !== path.trim()) return false;
  try { return review.content === renderMeetingRecord(title, transcript); }
  catch { return false; }
}
