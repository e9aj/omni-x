/** Bind a loaded Chat draft to the exact saved FIFO item before claiming it. */
export function requireExactQueuedDraft(
  draft: string,
  itemId: string,
  queue: ReadonlyArray<{ id: string; content: string }>,
): string {
  const item = queue.find((entry) => entry.id === itemId);
  if (!item || item.content !== draft || !draft.trim()) {
    throw new Error("Loaded queued draft differs from its saved text. Update the queued item or start the exact saved message; nothing was sent.");
  }
  return draft;
}
