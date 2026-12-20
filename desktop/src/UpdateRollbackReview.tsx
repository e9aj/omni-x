import { useState } from "react";
import type { VerifiedUpdateRecord } from "./update-review-comparison";
import { requireRollbackCandidate, rollbackReviewRecord, type RollbackChecks } from "./update-rollback-review";

export default function UpdateRollbackReview({ reference, candidate, installedVersion }: {
  reference: VerifiedUpdateRecord; candidate: VerifiedUpdateRecord; installedVersion: string | null;
}) {
  const plan = requireRollbackCandidate(reference, candidate, installedVersion);
  // The parent keys this component by both verified records and installed version.
  const [checks, setChecks] = useState<RollbackChecks>({ release: false, recovery: false, compatibility: false });
  const [notice, setNotice] = useState("");
  const record = plan && rollbackReviewRecord(plan, checks);
  if (!plan) return null;
  function exportReview() {
    if (!record) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(record, null, 2)], { type: "application/json;charset=utf-8" }));
    try {
      const link = document.createElement("a");
      link.href = url; link.download = "omnix-offline-rollback-review.json"; link.click();
      setNotice("Unsigned review worksheet prepared locally. It does not authorise installation.");
    } finally { URL.revokeObjectURL(url); }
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
      <input type="checkbox" checked={checks[field]} onChange={event => {
        const checked = event.target.checked;
        setChecks(current => ({ ...current, [field]: checked })); setNotice("");
      }} /> {label}
    </label>)}
    <button type="button" disabled={!record} onClick={exportReview}>Export unsigned review worksheet</button>
    {notice && <p role="status">{notice}</p>}
    <p className="muted">No files are installed, trust settings changed or rollback authorised here.</p>
  </section>;
}
