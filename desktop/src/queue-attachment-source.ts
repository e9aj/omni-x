import { invoke } from "@tauri-apps/api/core";
import { isQueuedTextFile, type QueuedAttachment } from "./queued-note-attachment";

export function readQueueAttachmentSource(attachment: QueuedAttachment, sessionId: string, itemId: string, path: string) {
  return isQueuedTextFile(attachment)
    ? invoke<{ path: string; content: string }>("backend_session_queue", {
      sessionId, action: "read_attachment", itemId, content: null, position: null,
    })
    : invoke<{ path: string; content: string }>("backend_brain_note", { path });
}
