import { readQueuedNoteDraft, sameQueuedAttachment, type QueuedAttachment } from "./queued-note-attachment";

export type QueueAttachmentItem = {
  id: string; content: string; dispatch_state: "pending" | "dispatching" | "review";
  attachment: QueuedAttachment | null;
};

/** Compare the exact saved reference, including the byte count, before displaying a draft. */
export function sameQueueAttachmentItem(left: QueueAttachmentItem, right: QueueAttachmentItem): boolean {
  const a = left.attachment, b = right.attachment;
  return left.id === right.id && left.content === right.content && left.dispatch_state === "pending" &&
    right.dispatch_state === "pending" && !!a && !!b && sameQueuedAttachment(a, b);
}

/** Read-only review. Both reads must refer to the same saved queue item. */
export async function reviewQueueAttachment(
  item: QueueAttachmentItem,
  readQueue: () => Promise<QueueAttachmentItem[]>,
  readNote: (path: string) => Promise<{ path: string; content: string }>,
): Promise<string> {
  const invalid = () => new Error("The queued message or attached note changed or could not be verified. Nothing was sent.");
  if (!item.attachment || item.dispatch_state !== "pending" || typeof item.content !== "string" ||
      !item.content.trim() || item.content.length > 8000) throw invalid();
  const attachment = JSON.parse(JSON.stringify(item.attachment)) as QueuedAttachment;
  const snapshot = { ...item, attachment };
  const matches = (queue: QueueAttachmentItem[]) => Array.isArray(queue) &&
    queue.length <= 50 && queue.filter((entry) => entry.id === snapshot.id).length === 1 &&
    queue.some((entry) => sameQueueAttachmentItem(snapshot, entry));
  if (!matches(await readQueue())) throw invalid();
  const draft = await readQueuedNoteDraft(snapshot.content, attachment, readNote);
  if (!matches(await readQueue())) throw invalid();
  return draft;
}
