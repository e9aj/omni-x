import { isQueuedTextFile, readQueuedNoteDraft, sameQueuedAttachment, type QueuedAttachment } from "./queued-note-attachment";
import type { QueueAttachmentItem } from "./queue-attachment-review";

export type ReviewedQueueEntry = { id: string; content: string; attachment?: QueuedAttachment; draft: string };

/** Only immutable protected file copies may join a reviewed automatic batch. */
export async function reviewProtectedQueuePrefix(queue: QueueAttachmentItem[],
  read: (item: QueueAttachmentItem, path: string) => Promise<{ path: string; content: string }>): Promise<ReviewedQueueEntry[]> {
  if (!Array.isArray(queue) || queue.length > 50) throw new Error("Invalid saved queue.");
  const entries: ReviewedQueueEntry[] = [];
  const ids = new Set<string>();
  for (const item of queue) {
    if (entries.length === 5 || item.dispatch_state !== "pending" || (item.attachment && !isQueuedTextFile(item.attachment))) break;
    if (!item.id || ids.has(item.id) || typeof item.content !== "string" || !item.content.trim() || item.content.length > 8000) {
      throw new Error("Invalid saved queue item.");
    }
    ids.add(item.id);
    const attachment = item.attachment ? JSON.parse(JSON.stringify(item.attachment)) as QueuedAttachment : undefined;
    const draft = attachment ? await readQueuedNoteDraft(item.content, attachment, path => read({ ...item, attachment }, path)) : item.content;
    entries.push({ id: item.id, content: item.content, attachment, draft });
  }
  return entries;
}

export function matchesReviewedQueueHead(item: QueueAttachmentItem | undefined, entry: ReviewedQueueEntry | undefined): boolean {
  return Boolean(item && entry && item.dispatch_state === "pending" && item.id === entry.id && item.content === entry.content &&
    (item.attachment && entry.attachment ? sameQueuedAttachment(item.attachment, entry.attachment) : !item.attachment && !entry.attachment));
}

export function sameReviewedQueueBatch(left: ReviewedQueueEntry[], right: ReviewedQueueEntry[]): boolean {
  return left.length === right.length && left.every((entry, index) => {
    const other = right[index];
    return entry.id === other.id && entry.content === other.content && entry.draft === other.draft &&
      (entry.attachment && other.attachment ? sameQueuedAttachment(entry.attachment, other.attachment) : !entry.attachment && !other.attachment);
  });
}
