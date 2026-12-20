import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Snapshot = { session_id: string; queue_id: string; queue_created: number; user_message_id: number;
  assistant_message_id: number; user_created: number; assistant_created: number; latest_message_id: number;
  provenance: "local_history_not_provider_confirmation"; snapshot_sha256: string;
  attachment_kind?: "protected_text" | "brain_reference"; attachment_sha256?: string };

function requireSnapshot(value: unknown, sessionId: string, id: string): Snapshot {
  if (!value || typeof value !== "object") throw new Error("The saved exchange is unavailable.");
  const s = value as Snapshot;
  if (s.session_id !== sessionId || s.queue_id !== id || s.provenance !== "local_history_not_provider_confirmation" ||
      !/^[a-f0-9]{64}$/.test(s.snapshot_sha256) ||
      ((s.attachment_kind !== undefined || s.attachment_sha256 !== undefined) &&
        (!["protected_text", "brain_reference"].includes(s.attachment_kind ?? "") || !/^[a-f0-9]{64}$/.test(s.attachment_sha256 ?? ""))) ||
      ![s.user_message_id, s.assistant_message_id, s.latest_message_id].every((n) => Number.isSafeInteger(n) && n > 0) ||
      s.assistant_message_id <= s.user_message_id || s.latest_message_id < s.assistant_message_id ||
      ![s.queue_created, s.user_created, s.assistant_created].every((n) => Number.isFinite(n) && n > 0) ||
      s.user_created <= s.queue_created || s.assistant_created < s.user_created) {
    throw new Error("The saved exchange is invalid.");
  }
  return s;
}

export default function QueueSendReconciliation({ sessionId, id, disabled, onReconciled }: {
  sessionId: string; id: string; disabled: boolean; onReconciled: () => void;
}) {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function preview() {
    if (disabled || busy) return;
    setBusy(true); setSnapshot(undefined); setConfirmed(false); setNotice("");
    try {
      const result = await invoke<{ removed: boolean; snapshot: unknown }>("backend_queue_reconciliation", { sessionId, id });
      if (result.removed !== false) throw new Error("Invalid preview.");
      setSnapshot(requireSnapshot(result.snapshot, sessionId, id));
    } catch { setNotice("No unique later saved exchange could be verified. Review the conversation before deciding whether to retry or remove the queue item."); }
    finally { setBusy(false); }
  }
  async function remove() {
    if (disabled || busy || !confirmed || !snapshot) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ removed: boolean; snapshot: unknown }>("backend_queue_reconciliation", {
        sessionId, id, snapshotSha256: snapshot.snapshot_sha256, confirmed: true,
      });
      if (result.removed !== true || requireSnapshot(result.snapshot, sessionId, id).snapshot_sha256 !== snapshot.snapshot_sha256) {
        throw new Error("Removal was not confirmed.");
      }
      setSnapshot(undefined); setConfirmed(false); onReconciled();
    } catch {
      setSnapshot(undefined); setConfirmed(false);
      setNotice("The queue or conversation changed, or removal could not be confirmed. Refresh the queue and review again.");
    } finally { setBusy(false); }
  }
  return <section aria-label="Reconcile interrupted queued send">
    <button type="button" disabled={disabled || busy} onClick={() => void preview()}>Review saved exchange for removal</button>
    {snapshot && <div className="candidate">
      <p>A unique exact user message{snapshot.attachment_kind === "protected_text" ? " including the verified protected text attachments" : snapshot.attachment_kind === "brain_reference" ? " including the rechecked Brain references" : ""} and immediately following assistant response were saved after this queue item was created.</p>
      <p>User message #{snapshot.user_message_id} · {new Date(snapshot.user_created * 1000).toLocaleString()}<br />
        Assistant message #{snapshot.assistant_message_id} · {new Date(snapshot.assistant_created * 1000).toLocaleString()}</p>
      <p className="muted">Inspect those messages in this conversation. Local history cannot establish whether a provider accepted the original request.</p>
      <small>Review snapshot {snapshot.snapshot_sha256}</small>
      <label><input type="checkbox" checked={confirmed} disabled={disabled || busy} onChange={(event) => setConfirmed(event.target.checked)} />
        I checked the saved exchange and confirm this queue item is already represented.</label>
      <button type="button" disabled={disabled || busy || !confirmed} onClick={() => void remove()}>Remove queue item without sending</button>
      <button type="button" disabled={busy} onClick={() => { setSnapshot(undefined); setConfirmed(false); }}>Cancel review</button>
    </div>}
    <p role="status">{notice}</p>
  </section>;
}
