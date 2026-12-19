export type QueueRetryHistory = { exactUserMessages: number; assistantAfterLastExactUser: boolean };

/** Inspect saved local history only; this cannot establish provider acceptance. */
export function reviewQueuedRetryHistory(content: string, value: unknown): QueueRetryHistory {
  if (!content || !value || typeof value !== "object" || Array.isArray(value)) throw new Error("Saved conversation history is unavailable.");
  const record = value as Record<string, unknown>;
  if (!Array.isArray(record.messages) || record.messages.length > 10_000) throw new Error("Saved conversation history is unavailable.");
  let exactUserMessages = 0;
  let lastExactUser = -1;
  for (let index = 0; index < record.messages.length; index++) {
    const message = record.messages[index];
    if (!message || typeof message !== "object" || Array.isArray(message)) throw new Error("Saved conversation history is unavailable.");
    const row = message as Record<string, unknown>;
    if (!["user", "assistant", "error", "system", "tool"].includes(String(row.role)) || typeof row.content !== "string") throw new Error("Saved conversation history is unavailable.");
    if (row.role === "user" && row.content === content) { exactUserMessages++; lastExactUser = index; }
  }
  return { exactUserMessages,
    assistantAfterLastExactUser: lastExactUser >= 0 && record.messages.slice(lastExactUser + 1).some((item: { role: string }) => item.role === "assistant") };
}
