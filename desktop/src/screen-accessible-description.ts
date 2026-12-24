import { scanScreenSensitiveText } from "./screen-sensitive-scan";
import type { ScreenSensitiveCategory } from "./screen-redaction";

export type ScreenDescriptionFields = { summary: string; detail: string; order: string };
export type ScreenDescriptionReview = { revision: number; fields: ScreenDescriptionFields; markdown: string };

function escapeText(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

/** Build an owner-authored text alternative. No image analysis or file access occurs. */
export function prepareScreenDescription(revision: number, fields: ScreenDescriptionFields): ScreenDescriptionReview {
  if (!Number.isSafeInteger(revision) || revision < 0 || !fields ||
      typeof fields.summary !== "string" || typeof fields.detail !== "string" || typeof fields.order !== "string" ||
      fields.summary.length > 160 || fields.detail.length > 2000 || fields.order.length > 2500 ||
      /[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(fields.summary) ||
      /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(fields.detail + fields.order) ||
      !fields.summary.trim() || !fields.detail.trim()) {
    throw new Error("Enter a short alternative and a detailed description within the local limits.");
  }
  const steps = fields.order.split(/\r\n|\r|\n/u).map(item => item.trim()).filter(Boolean);
  if (steps.length > 10 || steps.some(item => item.length > 250)) throw new Error("Use at most ten reading-order steps of 250 characters each.");
  const lines = ["# Screenshot accessibility description", "", "User-authored description. Accuracy and completeness require human review. No image is included.", "",
    "## Short alternative", "", escapeText(fields.summary.trim()), "", "## Detailed description", "",
    ...fields.detail.trim().split(/\r\n|\r|\n/u).map(line => escapeText(line)), ""];
  if (steps.length) lines.push("## Suggested reading order", "", ...steps.map((step, index) => `${index + 1}. ${escapeText(step)}`), "");
  return { revision, fields: { ...fields }, markdown: lines.join("\n") };
}

/** Require the exact same screenshot revision and authored fields at handoff. */
export function reviewedScreenDescription(review: ScreenDescriptionReview, revision: number, fields: ScreenDescriptionFields): string {
  const fresh = prepareScreenDescription(revision, fields);
  if (JSON.stringify(fresh) !== JSON.stringify(review)) throw new Error("The screenshot or description changed. Preview it again.");
  return fresh.markdown;
}

/** Return the reviewed short alternative as plain text for use in an accessibility field. */
export function reviewedScreenShortAlternative(review: ScreenDescriptionReview, revision: number, fields: ScreenDescriptionFields): string {
  reviewedScreenDescription(review, revision, fields);
  return fields.summary.trim();
}
/** Count possible private patterns in the exact owner-authored draft after revalidating it. */
export function reviewedScreenDescriptionSensitiveCounts(review: ScreenDescriptionReview, revision: number,
  fields: ScreenDescriptionFields): Record<ScreenSensitiveCategory, number> {
  reviewedScreenDescription(review, revision, fields);
  return scanScreenSensitiveText([fields.summary, fields.detail, fields.order].join("\n"));
}
