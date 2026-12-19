export type MinuteKind = "decision" | "action" | "question";
export type MinuteItem = { kind: MinuteKind; line: number; source: string; text: string; reviewed: boolean };
const LABELS = { decision: "Decisions", action: "Actions", question: "Open questions" } as const;
const clean = (value: unknown, limit: number): value is string =>
  typeof value === "string" && !!value.trim() && value.length <= limit && !/[\u0000-\u001f\u007f]/u.test(value);

export function extractMeetingMinutes(transcript: string): { items: MinuteItem[]; omitted: number } {
  if (typeof transcript !== "string" || transcript.length > 20_000) throw new Error("Transcript exceeds the local review limit.");
  const items: MinuteItem[] = [];
  const counts: Record<MinuteKind, number> = { decision: 0, action: 0, question: 0 };
  let section: MinuteKind | undefined, omitted = 0;
  for (const [index, raw] of transcript.replace(/\r\n?/g, "\n").split("\n").entries()) {
    const line = raw.trim();
    const heading = /^#{0,3}\s*(decisions(?: made)?|actions?(?: items)?|open questions|unresolved questions)\s*:?\s*$/i.exec(line);
    if (heading) {
      section = /^decision/i.test(heading[1]) ? "decision" : /^action/i.test(heading[1]) ? "action" : "question";
      continue;
    }
    const labelled = /^(decision|action|open question|unresolved question)\s*:\s*(.+)$/i.exec(line);
    const bullet = section ? /^\s*(?:[-*•]|\d+[.)])\s+(.+)$/.exec(raw) : null;
    if (line && !labelled && !bullet) section = undefined;
    const kind: MinuteKind | undefined = labelled ? (/^decision$/i.test(labelled[1]) ? "decision" : /^action$/i.test(labelled[1]) ? "action" : "question") : bullet ? section : undefined;
    const text = (labelled?.[2] ?? bullet?.[1] ?? "").trim();
    if (!kind || !text) continue;
    if (!clean(text, 500) || !clean(line, 1000) || counts[kind] >= 12) { ++omitted; continue; }
    ++counts[kind];
    items.push({ kind, line: index + 1, source: line, text, reviewed: false });
  }
  return { items, omitted };
}

/** Carry owner review only across unambiguous, unchanged source lines. */
export function reconcileMeetingMinutes(previous: MinuteItem[], previousSource: string, currentSource: string): {
  items: MinuteItem[]; omitted: number; retained: number; reset: number;
} {
  const before = extractMeetingMinutes(previousSource);
  const after = extractMeetingMinutes(currentSource);
  const key = (item: MinuteItem) => JSON.stringify([item.kind, item.source]);
  const counts = (items: MinuteItem[]) => {
    const result = new Map<string, number>();
    for (const item of items) result.set(key(item), (result.get(key(item)) ?? 0) + 1);
    return result;
  };
  const beforeCounts = counts(before.items), afterCounts = counts(after.items);
  const original = new Map(before.items.map((item) => [item.line, item]));
  const edits = new Map<number, MinuteItem>();
  const duplicateLines = new Set<number>();
  for (const item of previous) {
    if (edits.has(item.line)) duplicateLines.add(item.line);
    edits.set(item.line, item);
  }
  const previousByKey = new Map(before.items.map((item) => [key(item), item]));
  let retained = 0;
  const items = after.items.map((item) => {
    const id = key(item), old = previousByKey.get(id);
    // Omitted items may hide duplicates. A partial extraction cannot establish
    // uniqueness, so require a new review for every item in that case.
    if (before.omitted || after.omitted || beforeCounts.get(id) !== 1 || afterCounts.get(id) !== 1 ||
        !old || duplicateLines.has(old.line)) return item;
    const edit = edits.get(old.line), verified = original.get(old.line);
    if (!edit || !verified || key(edit) !== id || key(verified) !== id ||
        typeof edit.text !== "string" || edit.text.length > 500) return item;
    const reviewed = edit.reviewed === true && clean(edit.text, 500);
    if (reviewed) retained++;
    return { ...item, text: edit.text, reviewed };
  });
  return { items, omitted: after.omitted, retained,
    reset: Math.max(0, previous.filter((item) => item.reviewed).length - retained) };
}

/** Explain the loss of reviewed edits before the owner replaces a stale review. */
export function previewMeetingMinutesReconciliation(previous: MinuteItem[], previousSource: string, currentSource: string) {
  const result = reconcileMeetingMinutes(previous, previousSource, currentSource);
  const retained = new Set(result.items.filter((item) => item.reviewed).map((item) => JSON.stringify([item.kind, item.source])));
  const needsReview = previous.filter((item) => item.reviewed && !retained.has(JSON.stringify([item.kind, item.source])));
  return { ...result, needsReview };
}

function escapeMarkdown(text: string): string {
  return text.trim().replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

export function renderReviewedMeetingMinutes(title: string, items: MinuteItem[], source: string, current: string): string {
  if (!clean(title, 100) || !source || source !== current || items.length > 36) throw new Error("Review the current transcript and a valid title first.");
  const selected = items.filter((item) => item.reviewed);
  if (!selected.length || selected.some((item) => !Object.hasOwn(LABELS, item.kind) || !clean(item.text, 500) ||
      !Number.isSafeInteger(item.line) || item.line < 1)) throw new Error("Review at least one valid minute item.");
  const lines = [`# ${escapeMarkdown(title)}`, "", "Owner-reviewed draft from an untrusted transcript. These statements are not independently verified. No task has been created or sent.", ""];
  for (const kind of Object.keys(LABELS) as MinuteKind[]) {
    const group = selected.filter((item) => item.kind === kind);
    if (!group.length) continue;
    lines.push(`## ${LABELS[kind]}`, "", ...group.map((item) => `- ${escapeMarkdown(item.text)} · Transcript line ${item.line}`), "");
  }
  return lines.join("\n").trimEnd() + "\n";
}
