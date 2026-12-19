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

/** Save a fresh replacement request after the owner chooses to stop active work. */
export function prepareStoppedTaskFollowUp(draft: string, loadedQueuedId?: string): string {
  if (loadedQueuedId) {
    throw new Error("This draft is already a saved queued message. Edit that queue item instead of creating a duplicate.");
  }
  const content = draft.trim();
  if (!content || content.length > 8000) {
    throw new Error("A revised request must contain 1 to 8000 characters before it can be queued.");
  }
  return content;
}
