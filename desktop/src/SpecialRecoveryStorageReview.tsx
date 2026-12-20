import { useState } from "react";
import { discardUnreadableSpecialRecovery, unreadableSpecialRecovery } from "./migration-special-recovery";

/** Explicitly remove only unreadable special metadata; ordinary journal locks remain authoritative. */
export default function SpecialRecoveryStorageReview({ disabled }: { disabled: boolean }) {
  const [reviewed, setReviewed] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  let corrupt = false;
  try { corrupt = unreadableSpecialRecovery(localStorage) !== null; }
  catch { return <p role="alert">Special migration recovery storage is unavailable. Existing recovery locks remain unchanged.</p>; }
  if (!corrupt) return notice ? <p role="status">{notice}</p> : null;
  return <section className="candidate" aria-label="Unreadable special migration recovery">
    <p role="alert">Multipart or branch recovery metadata is unreadable. The ordinary recovery journal and its locks remain unchanged.</p>
    {reviewed === null ? <button type="button" disabled={disabled} onClick={() => {
      try { const raw = unreadableSpecialRecovery(localStorage); if (raw !== null) setReviewed(raw); }
      catch { setNotice("Recovery storage is unavailable. Nothing was changed."); }
    }}>Review removal of unreadable metadata</button> : <>
      <p>Removing this metadata may prevent reconstruction of affected parts or branches. Check saved Brain notes before resolving ordinary recovery locks.</p>
      <button type="button" disabled={disabled} onClick={() => {
        try { discardUnreadableSpecialRecovery(localStorage, reviewed); setReviewed(null); setNotice("Only unreadable special metadata was removed. Ordinary recovery locks remain unchanged."); }
        catch { setReviewed(null); setNotice("Recovery metadata changed or storage is unavailable. Nothing was removed."); }
      }}>Confirm remove unreadable metadata only</button>
      <button type="button" onClick={() => setReviewed(null)}>Cancel</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
