/** Validate descending, exclusive pages of saved monitoring decisions. */
export function requireMonitorHistoryCursor(history: Array<{ id: number }>, truncated: unknown, cursor: unknown, before?: number): void {
  if (!Array.isArray(history) || history.length > 20 || typeof truncated !== "boolean" ||
      (before !== undefined && (!Number.isSafeInteger(before) || before < 1 || !history.length)) ||
      history.some((entry, index) => !entry || !Number.isSafeInteger(entry.id) || entry.id < 1 ||
        (index > 0 && history[index - 1].id <= entry.id) || (before !== undefined && entry.id >= before)) ||
      (truncated ? history.length !== 20 || cursor !== history.at(-1)?.id : cursor !== null)) {
    throw new Error("Monitoring history cursor is invalid.");
  }
}
