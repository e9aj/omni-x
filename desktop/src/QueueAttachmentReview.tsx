import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { reviewQueueAttachment, sameQueueAttachmentItem, type QueueAttachmentItem } from "./queue-attachment-review";
import type { QueuedAttachment } from "./queued-note-attachment";
import { readQueueAttachmentSource } from "./queue-attachment-source";

export default function QueueAttachmentReview({ sessionId, item, disabled, onLoad }: {
  sessionId: string; item: QueueAttachmentItem; disabled: boolean; onLoad: () => void;
}) {
  const current = useRef({ sessionId, item, disabled });
  current.current = { sessionId, item, disabled };
  const [preview, setPreview] = useState<{ sessionId: string; item: QueueAttachmentItem; draft: string }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const visible = preview && preview.sessionId === sessionId && sameQueueAttachmentItem(preview.item, item) ? preview : undefined;

  async function review() {
    if (disabled || busy || !item.attachment || item.dispatch_state !== "pending") return;
    const snapshot = { ...item, attachment: JSON.parse(JSON.stringify(item.attachment)) as QueuedAttachment };
    const matches = () => !current.current.disabled && current.current.sessionId === sessionId &&
      sameQueueAttachmentItem(snapshot, current.current.item);
    setBusy(true); setPreview(undefined); setNotice("");
    try {
      const draft = await reviewQueueAttachment(snapshot, async () => {
        const result = await invoke<{ queue: QueueAttachmentItem[] }>("backend_session_queue", {
          sessionId, action: "list", itemId: null, content: null, position: null,
        });
        return result.queue;
      }, (path) => readQueueAttachmentSource(snapshot.attachment, sessionId, item.id, path));
      if (matches()) setPreview({ sessionId, item: snapshot, draft });
    } catch {
      if (matches()) setNotice("The saved queue item or Brain note could not be verified. Refresh the queue and review the note again. Nothing was sent.");
    } finally { setBusy(false); }
  }

  return <div className="queue-attachment-review">
    <button type="button" disabled={disabled || busy} onClick={() => void review()}>{busy ? "Verifying attachment…" : "Preview exact attached draft"}</button>
    {visible && <div className="candidate">
      <p className="muted">Read-only preview of the saved message and verified attachments. Loading opens the composer for another check and explicit Send.</p>
      <pre aria-label="Exact queued draft with attached Brain notes">{visible.draft}</pre>
      <button type="button" disabled={disabled} onClick={() => { setPreview(undefined); onLoad(); }}>Load for explicit send</button>
      <button type="button" onClick={() => setPreview(undefined)}>Close preview</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </div>;
}
