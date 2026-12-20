type QueueCandidate = { id: string; content: string; dispatch_state: string; attachment?: unknown };

/** A bounded foreground batch may contain only the unchanged plain FIFO prefix. */
export function planPlainQueueBatch(queue: QueueCandidate[]) {
  const items: Array<{ id: string; content: string }> = [];
  const seen = new Set<string>();
  if (!Array.isArray(queue) || queue.length > 50) throw new Error("Invalid saved queue.");
  let boundary: "attachment" | "review" | "limit" | "end" = "end";
  for (const item of queue) {
    if (!item || typeof item.id !== "string" || !item.id || typeof item.content !== "string" || !item.content.trim() || seen.has(item.id)) {
      throw new Error("Invalid saved queue item.");
    }
    if (items.length === 5) { boundary = "limit"; break; }
    if (item.dispatch_state !== "pending") { boundary = "review"; break; }
    if (item.attachment) { boundary = "attachment"; break; }
    seen.add(item.id);
    items.push({ id: item.id, content: item.content });
  }
  return { items, boundary };
}

/** Check the current FIFO head against the originally authorised item. */
export function matchesPlainQueueHead<T extends QueueCandidate>(head: T | undefined, authorised: { id: string; content: string } | undefined): head is T {
  return Boolean(head && authorised && head.id === authorised.id && head.content === authorised.content &&
    head.dispatch_state === "pending" && !head.attachment);
}

/** A newly read queue must match the batch actually displayed for authorisation. */
export function samePlainQueuePlan(a: ReturnType<typeof planPlainQueueBatch>, b: ReturnType<typeof planPlainQueueBatch>): boolean {
  return a.boundary === b.boundary && a.items.length === b.items.length &&
    a.items.every((item, index) => item.id === b.items[index].id && item.content === b.items[index].content);
}
