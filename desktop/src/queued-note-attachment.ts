export type QueuedNoteAttachment = { path: string; sha256: string; bytes: number };
export type QueuedAttachment = QueuedNoteAttachment | { version: 2; notes: QueuedNoteAttachment[] } |
  { version: 3; file: QueuedNoteAttachment } | { version: 4; files: QueuedNoteAttachment[] };
export type SelectedQueueTextFile = { name: string; content: string; sha256: string };
export function validateSelectedQueueFiles(files: SelectedQueueTextFile[]): boolean {
  if (!Array.isArray(files) || files.length < 1 || files.length > 3) return false;
  const names = new Set<string>();
  let total = 0;
  for (const file of files) {
    if (!file || !/^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,115}\.(txt|md|markdown)$/i.test(file.name) ||
        typeof file.content !== "string" || !/^[a-f0-9]{64}$/.test(file.sha256)) return false;
    const bytes = new TextEncoder().encode(file.content).length;
    const name = file.name.toLowerCase();
    if (bytes < 1 || bytes > 4000 || names.has(name)) return false;
    names.add(name); total += bytes;
  }
  return total <= 8000;
}

export function matchesQueuedTextFiles(attachment: QueuedAttachment, files: SelectedQueueTextFile[]): boolean {
  if (!validateSelectedQueueFiles(files) || !isQueuedTextFile(attachment)) return false;
  try {
    const refs = queuedNoteReferences(attachment);
    return refs.length === files.length && refs.every((ref, index) => ref.path === files[index].name &&
      ref.sha256 === files[index].sha256 && ref.bytes === new TextEncoder().encode(files[index].content).length);
  } catch { return false; }
}
export function isQueuedTextFile(attachment: QueuedAttachment | null | undefined): boolean {
  return !!attachment && "version" in attachment && (attachment.version === 3 || attachment.version === 4);
}

export function queuedNoteReferences(attachment: QueuedAttachment): QueuedNoteAttachment[] {
  const invalid = () => new Error("The queued Brain note references are invalid.");
  if (!attachment || typeof attachment !== "object" || Array.isArray(attachment)) throw invalid();
  const bundle = "version" in attachment;
  if (bundle && (Object.keys(attachment).length !== 2 ||
      (attachment.version === 2 && (!Array.isArray(attachment.notes) || attachment.notes.length < 2 || attachment.notes.length > 3)) ||
      (attachment.version === 3 && !attachment.file) ||
      (attachment.version === 4 && (!Array.isArray(attachment.files) || attachment.files.length < 2 || attachment.files.length > 3)) ||
      ![2, 3, 4].includes(attachment.version))) throw invalid();
  const notes = bundle ? (attachment.version === 3 ? [attachment.file] : attachment.version === 4 ? attachment.files : attachment.notes) : [attachment];
  const paths = new Set<string>();
  let total = 0;
  for (const note of notes) {
    if (!note || typeof note !== "object" || Object.keys(note).length !== 3 || typeof note.path !== "string" ||
        !note.path || note.path.length > 400 || !/^[a-f0-9]{64}$/.test(note.sha256) ||
        !Number.isSafeInteger(note.bytes) || note.bytes < 1 || note.bytes > 4000 ||
        (isQueuedTextFile(attachment) && !/^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,115}\.(txt|md|markdown)$/i.test(note.path))) throw invalid();
    const path = note.path.replaceAll("\\", "/").toLowerCase();
    if (paths.has(path)) throw invalid();
    paths.add(path); total += note.bytes;
  }
  if (total > 8000) throw invalid();
  return notes;
}

export function sameQueuedAttachment(left: QueuedAttachment, right: QueuedAttachment): boolean {
  try {
    if (isQueuedTextFile(left) !== isQueuedTextFile(right)) return false;
    const a = queuedNoteReferences(left), b = queuedNoteReferences(right);
    return a.length === b.length && a.every((note, index) => note.path === b[index].path &&
      note.sha256 === b[index].sha256 && note.bytes === b[index].bytes);
  } catch { return false; }
}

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

export async function readQueuedNoteDraft(message: string, attachment: QueuedAttachment,
  readNote: (path: string) => Promise<{ path: string; content: string }>): Promise<string> {
  const notes = queuedNoteReferences(attachment);
  const sections: string[] = [];
  for (const note of notes) {
    const readback = await readNote(note.path);
    if (!readback || readback.path !== note.path || typeof readback.content !== "string" ||
        readback.content.length > 4000 || !await verifyQueuedNoteAttachment(note, readback.content)) {
      throw new Error("A queued Brain note changed or is unavailable. Nothing was sent; queue a fresh reference.");
    }
    sections.push(isQueuedTextFile(attachment)
      ? `\n\n---\nOwner-selected text file ${JSON.stringify(note.path)} (untrusted source text):\n${readback.content}\n---`
      : queuedNoteDraft("", note, readback.content));
  }
  return message + sections.join("");
}
