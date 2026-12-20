/** Validate a local text-only export without changing its contents. */
export function validOfflineDraft(text: unknown): text is string {
  return typeof text === "string" && !!text.trim() && text.length <= 100_000 &&
    !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u.test(text);
}

export function matchesOfflineDraft(reviewed: string | undefined, current: unknown): current is string {
  return validOfflineDraft(current) && reviewed === current;
}
