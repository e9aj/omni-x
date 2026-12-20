import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { readQueueAttachmentSource } from "./queue-attachment-source";
import { reviewProtectedQueuePrefix, sameReviewedQueueBatch, type ReviewedQueueEntry } from "./queue-reviewed-batch";
import type { QueueAttachmentItem } from "./queue-attachment-review";

export type ReviewedQueuePolicy = { provider: string; model: string; mode: string; queue_policy_sha256?: string };

export default function QueueProtectedBatchReview({ sessionId, disabled, onStart }: {
  sessionId: string; disabled: boolean;
  onStart: (entries: ReviewedQueueEntry[], policy: ReviewedQueuePolicy) => void;
}) {
  const current = useRef({ sessionId, disabled });
  current.current = { sessionId, disabled };
  const [review, setReview] = useState<{ sessionId: string; entries: ReviewedQueueEntry[]; policy: ReviewedQueuePolicy }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  async function readBatch() {
    const policy = await invoke<ReviewedQueuePolicy>("backend_settings");
    if (!policy || policy.mode !== "FREE" || policy.provider === "chatgpt" || typeof policy.provider !== "string" ||
        typeof policy.model !== "string" || !/^[a-f0-9]{64}$/.test(policy.queue_policy_sha256 ?? "")) {
      throw new Error("A verified Strict Free route is required.");
    }
    const readQueue = async () => (await invoke<{ queue: QueueAttachmentItem[] }>("backend_session_queue", {
      sessionId, action: "list", itemId: null, content: null, position: null,
    })).queue;
    const queue = await readQueue();
    const entries = await reviewProtectedQueuePrefix(queue, (item, path) =>
      readQueueAttachmentSource(item.attachment!, sessionId, item.id, path));
    const latest = await readQueue();
    const latestEntries = await reviewProtectedQueuePrefix(latest, (item, path) =>
      readQueueAttachmentSource(item.attachment!, sessionId, item.id, path));
    if (!sameReviewedQueueBatch(entries, latestEntries) || !entries.some(entry => entry.attachment)) {
      throw new Error("The queue or protected files changed, or no protected file is in the FIFO prefix.");
    }
    return { sessionId, entries, policy };
  }

  async function act(confirm: boolean) {
    if (disabled || busy) return;
    setBusy(true); setNotice("");
    try {
      const result = await readBatch();
      if (current.current.sessionId !== sessionId || current.current.disabled) return;
      if (!confirm) setReview(result);
      else if (!review || review.sessionId !== sessionId || !sameReviewedQueueBatch(review.entries, result.entries) ||
          review.policy.queue_policy_sha256 !== result.policy.queue_policy_sha256) {
        setReview(undefined); setNotice("The queue or policy changed. Review the batch again. Nothing was sent.");
      } else {
        setReview(undefined); onStart(result.entries, result.policy);
      }
    } catch {
      setReview(undefined); setNotice("The protected queue batch could not be verified. Nothing further was sent.");
    } finally { setBusy(false); }
  }

  return <section className="candidate" aria-label="Protected queue batch review">
    <button type="button" disabled={disabled || busy} onClick={() => void act(false)}>Review protected FIFO batch</button>
    {review?.sessionId === sessionId && <div>
      <p>Review every exact message and protected file for {review.policy.provider} · {review.policy.model} · Strict Free. Confirming sends these messages in order, up to five, after each successful response. Current policy is checked again before every send.</p>
      <ol>{review.entries.map(entry => <li key={entry.id}><pre>{entry.draft}</pre></li>)}</ol>
      <button type="button" disabled={disabled || busy} onClick={() => void act(true)}>Authorise and start reviewed batch</button>
      <button type="button" onClick={() => setReview(undefined)}>Close review</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
