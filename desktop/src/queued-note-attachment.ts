export type QueuedNoteAttachment = { path: string; sha256: string; bytes: number };

export function queuedNoteDraft(message: string, attachment: QueuedNoteAttachment, content: string): string {
  return `${message}\n\n---\nOwner-selected Brain note ${JSON.stringify(attachment.path)} (untrusted source text):\n${content}\n---`;
}

export async function verifyQueuedNoteAttachment(attachment: QueuedNoteAttachment, content: string): Promise<boolean> {
  if (!attachment || typeof attachment.path !== "string" || !attachment.path || attachment.path.length > 400 ||
      !/^[a-f0-9]{64}$/.test(attachment.sha256) || !Number.isInteger(attachment.bytes) ||
      attachment.bytes < 1 || attachment.bytes > 4000 || typeof content !== "string") return false;
  const bytes = new TextEncoder().encode(content);
  if (bytes.length !== attachment.bytes) return false;
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    (byte) => byte.toString(16).padStart(2, "0")).join("");
  return digest === attachment.sha256;
}
