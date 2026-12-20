import type { SelectedQueueTextFile } from "./queued-note-attachment";

export async function inspectQueueTextFile(file: Pick<File, "name" | "size" | "arrayBuffer">): Promise<SelectedQueueTextFile> {
  if (!/^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,115}\.(txt|md|markdown)$/i.test(file.name) || file.size < 1 || file.size > 4000) {
    throw new Error("Choose a text or Markdown file of at most 4,000 bytes with a simple file name.");
  }
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error("The selected file changed.");
  const content = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(content)) throw new Error("The file contains unsupported control characters.");
  const sha256 = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)), b => b.toString(16).padStart(2, "0")).join("");
  return { name: file.name, content, sha256 };
}
