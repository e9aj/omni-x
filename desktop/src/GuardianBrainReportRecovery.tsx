import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import {
  GUARDIAN_REPORT_JOURNAL_EVENT, discardInvalidGuardianReportLocks, inspectGuardianReportLock, readGuardianReportLocks,
  reviewGuardianReportConflict, settleGuardianReportLock, type GuardianReportLock,
} from "./guardian-brain-report";

type Review = {
  lock: GuardianReportLock;
  state: "absent" | "exact" | "different";
  sha256: string | null;
  content?: string;
};
const read = (path: string) => invoke<unknown>("backend_brain_note", { path });
const equal = (a: GuardianReportLock, b: GuardianReportLock) => JSON.stringify(a) === JSON.stringify(b);

export function GuardianBrainReportRecovery({ disabled }: { disabled: boolean }) {
  const [locks, setLocks] = useState<GuardianReportLock[]>([]);
  const [invalid, setInvalid] = useState(false);
  const [review, setReview] = useState<Review>();
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    function refresh() {
      try { setLocks(readGuardianReportLocks(localStorage)); setInvalid(false); }
      catch { setLocks([]); setInvalid(true); }
      setReview(undefined); setAcknowledged(false);
    }
    refresh();
    window.addEventListener("storage", refresh);
    window.addEventListener(GUARDIAN_REPORT_JOURNAL_EVENT, refresh);
    return () => {
      window.removeEventListener("storage", refresh);
      window.removeEventListener(GUARDIAN_REPORT_JOURNAL_EVENT, refresh);
    };
  }, []);
  async function inspect(lock: GuardianReportLock) {
    if (disabled || busy) return;
    setBusy(true); setReview(undefined); setAcknowledged(false); setNotice("");
    try {
      const result = await inspectGuardianReportLock(localStorage, lock, read);
      setReview({ lock, ...result });
      setNotice("Local note checked. Review the outcome before releasing this recovery lock.");
    } catch { setNotice("The recovery state could not be checked. The lock remains."); }
    finally { setBusy(false); }
  }
  async function reveal() {
    if (disabled || busy || !review || review.state !== "different") return;
    setBusy(true); setAcknowledged(false);
    try {
      const result = await reviewGuardianReportConflict(localStorage, review.lock, read);
      if (result.sha256 !== review.sha256) { setReview(undefined); setNotice("The note changed. Check it again."); return; }
      setReview({ ...review, content: result.content });
      setNotice("Review the existing local note. Releasing the lock leaves that note unchanged.");
    } catch { setReview(undefined); setNotice("The existing note could not be reviewed. The lock remains."); }
    finally { setBusy(false); }
  }
  async function settle() {
    if (disabled || busy || !review || !acknowledged || (review.state === "different" && review.content === undefined)) return;
    setBusy(true);
    try {
      await settleGuardianReportLock(localStorage, review.lock, review.sha256, read);
      window.dispatchEvent(new Event(GUARDIAN_REPORT_JOURNAL_EVENT));
      setNotice("Recovery lock released. No Brain note was changed.");
    } catch {
      setReview(undefined); setAcknowledged(false);
      setNotice("The note or recovery state changed. Check it again; the lock remains.");
    } finally { setBusy(false); }
  }
  async function discardInvalid() {
    if (disabled || busy || !invalid || !acknowledged) return;
    setBusy(true);
    try {
      await discardInvalidGuardianReportLocks(localStorage);
      window.dispatchEvent(new Event(GUARDIAN_REPORT_JOURNAL_EVENT));
      setNotice("Unreadable recovery metadata was discarded. No Brain note was changed.");
    } catch { setNotice("The recovery metadata changed or could not be discarded."); }
    finally { setBusy(false); }
  }
  if (!locks.length && !invalid && !notice) return null;
  return <section className="candidate" aria-label="Guardian Brain report recovery">
    <h4>Local report recovery</h4>
    <p>Unconfirmed report creation keeps a destination locked. Checks only read local Brain notes. Recovery never changes a note.</p>
    {invalid && <>
      <p role="alert">Report recovery metadata could not be read. Inspect potentially affected Brain notes before discarding the unreadable metadata.</p>
      <label><input type="checkbox" checked={acknowledged} disabled={disabled || busy} onChange={(event) => setAcknowledged(event.target.checked)} />
        I understand the unreadable recovery records will be discarded.</label>
      <button type="button" disabled={disabled || busy || !acknowledged} onClick={() => void discardInvalid()}>Discard unreadable recovery metadata</button>
    </>}
    <ul>{locks.map((lock) => <li key={lock.path}>
      <code>{lock.path}</code> · assessment {lock.assessmentId}
      <button type="button" disabled={disabled || busy} onClick={() => void inspect(lock)}>Check local note</button>
    </li>)}</ul>
    {review && locks.some((lock) => equal(lock, review.lock)) && <div>
      <p>{review.state === "absent" ? "No note exists at this destination." : review.state === "exact" ?
        "The saved note matches the attempted report." : "A different note exists at this destination."}</p>
      {review.state === "different" && review.content === undefined &&
        <button type="button" disabled={disabled || busy} onClick={() => void reveal()}>Review existing note</button>}
      {review.content !== undefined && <label>Existing local note<textarea className="document-preview" readOnly rows={10} value={review.content} /></label>}
      {(review.state !== "different" || review.content !== undefined) && <>
        <label><input type="checkbox" checked={acknowledged} disabled={disabled || busy} onChange={(event) => setAcknowledged(event.target.checked)} />
          I have reviewed this outcome and want to release the recovery lock.</label>
        <button type="button" disabled={disabled || busy || !acknowledged} onClick={() => void settle()}>Release reviewed lock</button>
      </>}
    </div>}
    <p role="status">{notice}</p>
  </section>;
}
