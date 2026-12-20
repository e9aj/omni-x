import { parseLocalHtmlReview, type LocalHtmlReview } from "./local-html-review";

type ChangeSpan = { before: string[]; after: string[]; prefix: number; suffix: number; beforeOmitted: number; afterOmitted: number };

/** A bounded contiguous difference, preserving order and duplicate entries. */
function changedSpan(before: string[], after: string[], limit: number): ChangeSpan | null {
  let prefix = 0, suffix = 0;
  while (prefix < before.length && prefix < after.length && before[prefix] === after[prefix]) prefix++;
  if (prefix === before.length && prefix === after.length) return null;
  while (suffix < before.length - prefix && suffix < after.length - prefix &&
    before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) suffix++;
  const oldPart = before.slice(prefix, before.length - suffix);
  const newPart = after.slice(prefix, after.length - suffix);
  return { before: oldPart.slice(0, limit), after: newPart.slice(0, limit), prefix, suffix,
    beforeOmitted: Math.max(0, oldPart.length - limit), afterOmitted: Math.max(0, newPart.length - limit) };
}

/** Compare only the bounded, already displayed review data. No file is opened. */
export function reviewLocalHtmlChanges(previous: LocalHtmlReview, latest: LocalHtmlReview) {
  const before = parseLocalHtmlReview(previous), after = parseLocalHtmlReview(latest);
  const outline = (review: LocalHtmlReview) => review.outline.map(item =>
    `${item.type === "heading" ? `Heading ${item.level}` : "Link label"}: ${item.label}`);
  const forms = (review: LocalHtmlReview) => review.forms.map((form, index) =>
    `Form ${index + 1}: ${form.controls.map(control => `${control.type}${control.required ? " (required)" : ""}${control.disabled ? " (disabled)" : ""}`).join(", ") || "no controls"}`);
  const oldText = Array.from(before.text), newText = Array.from(after.text);
  const text = changedSpan(oldText, newText, 800);
  const textContext = text ? {
    preceding: oldText.slice(Math.max(0, text.prefix - 48), text.prefix).join(""),
    following: text.suffix ? oldText.slice(oldText.length - text.suffix, oldText.length - text.suffix + 48).join("") : "",
  } : null;
  const outlineChange = changedSpan(outline(before), outline(after), 8);
  const formChange = changedSpan(forms(before), forms(after), 8);
  const limitsChanged = before.text_limited !== after.text_limited || before.outline_limited !== after.outline_limited ||
    before.forms_limited !== after.forms_limited;
  return { text, textContext, outline: outlineChange, forms: formChange, limitsChanged };
}
