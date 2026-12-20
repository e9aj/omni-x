type Review = { conversation_id: string; source_sha256: string; content: string };
type Receipt = { conversation_id: string; source_sha256: string; content_sha256: string };
const digest = /^[a-f0-9]{64}$/;

/** Return only the exact reviewed note. No source reads or writes occur here. */
export async function reviewedMigrationMarkdown(review: Review, receipt: Receipt, source: string, id: string): Promise<string> {
  if (!id || id.length > 220 || !digest.test(source) || !digest.test(receipt.content_sha256) ||
      review.conversation_id !== id || receipt.conversation_id !== id ||
      review.source_sha256 !== source || receipt.source_sha256 !== source ||
      typeof review.content !== "string" || !review.content.trim() || review.content.length > 500_000 ||
      /\p{Cc}/u.test(review.content.replace(/[\n\r\t]/gu, "")) || !globalThis.crypto?.subtle) {
    throw new Error("The exact reviewed note could not be verified.");
  }
  const bytes = new TextEncoder().encode(review.content);
  if (bytes.length > 2_000_000 || new TextDecoder("utf-8", { fatal: true }).decode(bytes) !== review.content) {
    throw new Error("The reviewed note cannot be exported as UTF-8.");
  }
  const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const actual = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("");
  if (actual !== receipt.content_sha256) throw new Error("The note differs from the reviewed text.");
  return review.content;
}
