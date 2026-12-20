import { invoke } from "@tauri-apps/api/core";
import { isQueuedTextFile, queuedNoteReferences, type QueuedAttachment } from "./queued-note-attachment";

export async function readQueueAttachmentSource(attachment: QueuedAttachment, sessionId: string, itemId: string, path: string) {
  if (!isQueuedTextFile(attachment)) return invoke<{ path: string; content: string }>("backend_brain_note", { path });
  const result = await invoke<{ path: string; content: string } | { files: { path: string; content: string }[] }>("backend_session_queue", {
    sessionId, action: "read_attachment", itemId, content: null, position: null,
  });
  if (!("version" in attachment) || attachment.version !== 4) {
    if (!("path" in result) || result.path !== path) throw new Error("The queued file changed.");
    return result;
  }
  const refs = queuedNoteReferences(attachment);
  if (!("files" in result) || !Array.isArray(result.files) || result.files.length !== refs.length ||
      result.files.some((file, index) => !file || file.path !== refs[index].path || typeof file.content !== "string")) {
    throw new Error("The queued file bundle changed.");
  }
  const found = result.files.find(file => file.path === path);
  if (!found) throw new Error("The queued file is unavailable.");
  return found;
}
