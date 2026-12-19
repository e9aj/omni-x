import { renderReviewedMeetingMinutes, type MinuteItem } from "./meeting-minutes";

/** Bind a draft to the exact source, selections and edited minute text. */
export function meetingFollowUpReviewKey(title: string, items: MinuteItem[], source: string, current: string): string {
  return JSON.stringify([title, items, source, current]);
}

/** Prepare a local, unaddressed follow-up from the exact reviewed minute items. */
export function prepareMeetingFollowUp(title: string, items: MinuteItem[], source: string, current: string): string {
  // Reuse the minutes boundary for source freshness, item limits and valid text.
  renderReviewedMeetingMinutes(title, items, source, current);
  const selected = items.filter(item => item.reviewed);
  const lines = [`Subject: Meeting follow-up — ${title.trim()}`, "", "Hello,", "", "Here is the follow-up from our meeting.", ""];
  for (const [kind, label] of [["decision", "Decisions noted"], ["action", "Actions noted"],
    ["question", "Open questions"]] as const) {
    const group = selected.filter(item => item.kind === kind);
    if (group.length) lines.push(label + ":", ...group.map(item => `- ${item.text.trim()}`), "");
  }
  lines.push("Please let me know if anything needs correcting.", "", "Kind regards,");
  const draft = lines.join("\n");
  if (draft.length > 24_000) throw new Error("The follow-up exceeds the local draft limit.");
  return draft;
}

/** Keep edited email text inert when staging it in a Markdown document. */
export function meetingFollowUpStudioDraft(draft: string): string {
  if (typeof draft !== "string" || !draft.trim() || draft.length > 24_000 ||
      /[\u0000-\u0008\u000b-\u001f\u007f]/u.test(draft)) {
    throw new Error("Enter a valid local follow-up draft within 24,000 characters.");
  }
  const normalised = draft.replace(/\r\n?/g, "\n");
  const fence = "`".repeat(Math.max(3, ...Array.from(normalised.matchAll(/`+/g), m => m[0].length + 1)));
  return `# Meeting follow-up draft\n\nUnsent, owner-reviewed local draft. No recipients have been selected.\n\n${fence}text\n${normalised}\n${fence}\n`;
}
