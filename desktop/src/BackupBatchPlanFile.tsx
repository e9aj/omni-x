import { useEffect, useRef, useState } from "react";
import { BACKUP_PLAN_FILE_LIMIT, exportBackupPlan, importBackupPlan } from "./backup-batch-plan-file";
import type { BackupBatchItem } from "./backup-note-batch";
import type { BackupNote } from "./backup-note-preview";

export function BackupBatchPlanFile({ archive, listing, batch, onImport }: {
  archive: string; listing: BackupNote[]; batch: BackupBatchItem[];
  onImport: (items: BackupBatchItem[]) => boolean;
}) {
  const [review, setReview] = useState<{ mode: "export" | "import"; text: string; signature: string }>();
  const [confirmed, setConfirmed] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const signature = JSON.stringify([archive, listing, batch]);
  const latest = useRef(signature);
  latest.current = signature;
  useEffect(() => () => { generation.current++; }, []);

  function previewExport() {
    try {
      const text = exportBackupPlan(batch, listing);
      setReview({ mode: "export", text, signature }); setConfirmed(false);
      setNotice("Review the exact metadata before downloading.");
    } catch (error) { setReview(undefined); setConfirmed(false); setNotice(String(error)); }
  }
  async function choose(file?: File) {
    const ticket = ++generation.current;
    setReview(undefined); setConfirmed(false); setNotice("");
    if (!file) return;
    if (file.size > BACKUP_PLAN_FILE_LIMIT) { setNotice("The recovery plan exceeds 16 KB."); return; }
    try {
      const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      importBackupPlan(text, listing);
      if (ticket !== generation.current || latest.current !== signature) return;
      setReview({ mode: "import", text, signature });
      setNotice("Review the plan against the authenticated archive listing.");
    } catch (error) { if (ticket === generation.current) setNotice(String(error)); }
  }
  function apply() {
    if (!review || !confirmed || review.signature !== signature) return;
    try {
      if (review.mode === "export") {
        if (exportBackupPlan(batch, listing) !== review.text) throw new Error("The plan changed.");
        const url = URL.createObjectURL(new Blob([review.text], { type: "application/json;charset=utf-8" }));
        const link = document.createElement("a"); link.href = url; link.download = "omnix-backup-note-plan.json"; link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        setNotice("The metadata-only plan was offered for local download.");
      } else {
        const items = importBackupPlan(review.text, listing);
        if (!onImport(items)) return;
        setNotice("Plan reopened for destination checks. No notes were created.");
      }
      setReview(undefined); setConfirmed(false);
    } catch (error) { setReview(undefined); setConfirmed(false); setNotice(String(error)); }
  }
  return <details className="candidate">
    <summary>Save or reopen a recovery batch plan</summary>
    <p>Plans contain note paths, destination paths, sizes and hashes. They contain no note text or passphrase. Keep the file private. Reopen only after authenticating the archive listing.</p>
    <button type="button" disabled={!batch.length || !listing.length} onClick={previewExport}>Preview batch plan for download</button>
    <label>Open local recovery plan<input type="file" accept=".json,application/json" disabled={!listing.length}
      onChange={event => { const file = event.target.files?.[0]; event.target.value = ""; void choose(file); }} /></label>
    {review && review.signature !== signature && <p role="alert">The archive listing or batch changed. Preview the plan again.</p>}
    {review && review.signature === signature && <>
      <label>Exact plan metadata<textarea readOnly rows={8} className="document-preview" value={review.text} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
        I reviewed this exact metadata and its paths</label>
      <button type="button" disabled={!confirmed} onClick={apply}>{review.mode === "export" ? "Download reviewed plan" : "Reopen reviewed plan"}</button>
    </>}
    {review && <button type="button" onClick={() => { setReview(undefined); setConfirmed(false); }}>Discard plan preview</button>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
