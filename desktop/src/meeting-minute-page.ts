import type { MinuteItem } from "./meeting-minutes";

/** Retain original item indices so edits and reviews apply across filtered pages. */
export function meetingMinutePage(items: MinuteItem[], query: string, page: number) {
  const needle = query.trim().toLocaleLowerCase("en-GB");
  const matches = items.map((item, index) => ({ item, index })).filter(({ item }) =>
    [item.kind, item.source, item.text, String(item.line)].some(value => value.toLocaleLowerCase("en-GB").includes(needle)));
  const pages = Math.max(1, Math.ceil(matches.length / 20));
  const current = Math.max(0, Math.min(Number.isSafeInteger(page) ? page : 0, pages - 1));
  return { rows: matches.slice(current * 20, (current + 1) * 20), total: matches.length, page: current, pages };
}
