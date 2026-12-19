export type MeetingRecordReview = { path: string; content: string };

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

/** Confirm the exact currently reviewed bytes and destination before create-only save. */
export function meetingRecordMatchesReview(review: MeetingRecordReview | null, path: string, title: string, transcript: string): boolean {
  if (!review || !path.trim() || review.path !== path.trim()) return false;
  try { return review.content === renderMeetingRecord(title, transcript); }
  catch { return false; }
}
