/** Temporary, image-scoped history for locally applied text transformations. */
export type ScreenTextHistory = {
  revision: number;
  current: string;
  past: string[];
  future: string[];
};

const LIMIT = 10;
const valid = (text: unknown): text is string => typeof text === "string" && text.length <= 20_000;
const validRevision = (revision: number) => Number.isSafeInteger(revision) && revision >= 0;

export function recordScreenTextChange(history: ScreenTextHistory | null, revision: number,
  current: string, next: string): ScreenTextHistory | null {
  if (!validRevision(revision) || !valid(current) || !valid(next)) return null;
  if (current === next) return history?.revision === revision && history.current === current ? history : null;
  const past = history?.revision === revision && history.current === current ? history.past : [];
  return { revision, current: next, past: [...past, current].slice(-LIMIT), future: [] };
}

/** Group typing within one explicit editing session into a single undo revision. */
export function recordScreenManualTextChange(history: ScreenTextHistory | null, revision: number,
  current: string, next: string, continuing: boolean): ScreenTextHistory | null {
  if (continuing && history?.revision === revision && history.current === current &&
      validRevision(revision) && valid(current) && valid(next)) {
    if (current === next) return history;
    return { ...history, current: next, future: [] };
  }
  return recordScreenTextChange(history, revision, current, next);
}

export function moveScreenTextHistory(history: ScreenTextHistory | null, revision: number,
  current: string, direction: "undo" | "redo"): ScreenTextHistory | null {
  if (!history || !validRevision(revision) || history.revision !== revision || history.current !== current
      || !valid(current)) return null;
  const source = direction === "undo" ? history.past : history.future;
  const next = source.at(-1);
  if (!valid(next)) return null;
  return direction === "undo"
    ? { ...history, current: next, past: history.past.slice(0, -1), future: [...history.future, current].slice(-LIMIT) }
    : { ...history, current: next, future: history.future.slice(0, -1), past: [...history.past, current].slice(-LIMIT) };
}
