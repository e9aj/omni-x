import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { VerifiedUpdateRecord } from "./update-review-comparison";
import { requireRollbackCandidate, rollbackReviewRecord, type RollbackChecks } from "./update-rollback-review";

export default function UpdateRollbackReview({ reference, candidate, installedVersion }: {
  reference: VerifiedUpdateRecord; candidate: VerifiedUpdateRecord; installedVersion: string | null;
}) {
  const plan = requireRollbackCandidate(reference, candidate, installedVersion);
  // The parent keys this component by both verified records and installed version.
  const [checks, setChecks] = useState<RollbackChecks>({ release: false, recovery: false, compatibility: false });
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const record = plan && rollbackReviewRecord(plan, checks);
  if (!plan) return null;
  async function exportReview() {
    if (!record || saving.current) return;
    saving.current = true; setBusy(true); setNotice("");
    try {
      const saved = await invoke<boolean>("save_update_rollback_worksheet", { json: JSON.stringify(record, null, 2) });
      setNotice(saved ? "Unsigned worksheet saved as a new local file. No installation was authorised." : "Save cancelled.");
    } catch {
      setNotice("The worksheet could not be confirmed saved. Check the selected destination before retrying.");
    } finally { saving.current = false; setBusy(false); }
  }
  return <section className="candidate" aria-label="Local rollback review">
    <h4>Review an older signed version</h4>
    <p>The reference version matches the installed version number. Its artifact has not been compared with the installed files.</p>
    <p>Candidate {plan.candidate.version} · {plan.candidate.artifact_name} · {plan.candidate.artifact_size.toLocaleString()} bytes · <code>{plan.candidate.sha256}</code></p>
    <p>Reference {plan.reference.version} · {plan.reference.artifact_name} · {plan.reference.artifact_size.toLocaleString()} bytes · <code>{plan.reference.sha256}</code></p>
    <p>Supplied key SHA-256 <code>{plan.signing_key_sha256}</code></p>
    <p className="muted">Complete these checks through your own trusted release process. The worksheet records your statements only. OMNI-X cannot verify them.</p>
    {([ ["release", "I independently checked release policy, signing-key ownership and revocation."],
      ["recovery", "I reviewed a usable data backup and recovery plan."],
      ["compatibility", "I reviewed application and data compatibility for this downgrade."] ] as const).map(([field, label]) => <label key={field}>
      <input type="checkbox" disabled={busy} checked={checks[field]} onChange={event => {
        const checked = event.target.checked;
        setChecks(current => ({ ...current, [field]: checked })); setNotice("");
      }} /> {label}
    </label>)}
    <button type="button" disabled={!record || busy} onClick={() => void exportReview()}>Export unsigned review worksheet</button>
    {notice && <p role="status">{notice}</p>}
    <p className="muted">No files are installed, trust settings changed or rollback authorised here.</p>
  </section>;
}
