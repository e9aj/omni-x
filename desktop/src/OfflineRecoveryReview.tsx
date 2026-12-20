import { useState } from "react";
import { classifyRecoveryCheck, recoveryGuidance, type RecoveryCheckResult } from "./offline-recovery";
import OfflineDraftExport from "./OfflineDraftExport";

export default function OfflineRecoveryReview({ connected, onCheck, draft }: {
  connected: boolean;
  onCheck: () => Promise<boolean | undefined>;
  draft?: string;
}) {
  const [result, setResult] = useState<RecoveryCheckResult>();
  const [busy, setBusy] = useState(false);
  const [draftReviewed, setDraftReviewed] = useState(false);

  async function check() {
    if (busy) return;
    setBusy(true);
    try { setResult(classifyRecoveryCheck(await onCheck())); }
    catch { setResult("unknown"); }
    finally { setBusy(false); }
  }

  return <details className="candidate" aria-label="Local connection recovery">
    <summary>Local connection recovery</summary>
    <p className="muted">Use this checklist to review the local connection. The check only requests runtime health. It does not restart processes, change settings or contact a model provider.</p>
    {!connected && <p>Keep this window open if you have an unsent draft. Drafts may be lost when the window closes.</p>}
    {!connected && draft && <OfflineDraftExport draft={draft} />}
    <label><input type="checkbox" checked={draftReviewed} onChange={(event) => setDraftReviewed(event.target.checked)} /> I have reviewed any unsent text and preserved it separately if needed.</label>
    <button type="button" disabled={busy} onClick={() => void check()}>{busy ? "Checking local connection…" : "Check local connection"}</button>
    <p role="status" aria-live="polite">{result === "unknown" ? recoveryGuidance(result) : connected ? recoveryGuidance("connected") : result === "unavailable" ? recoveryGuidance(result) : "The runtime is currently unavailable."}</p>
    <p className="muted">If the check remains unavailable, keep your work safe and use the owner support process. No cause has been diagnosed automatically.</p>
    <button type="button" onClick={() => { setDraftReviewed(false); setResult(undefined); }} disabled={busy}>Reset checklist</button>
  </details>;
}
