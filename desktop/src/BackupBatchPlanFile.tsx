import { useEffect, useRef, useState } from "react";
import { BACKUP_PLAN_FILE_LIMIT, exportBackupPlan, importBackupPlan } from "./backup-batch-plan-file";
import type { BackupBatchItem } from "./backup-note-batch";
import type { BackupNote } from "./backup-note-preview";
import { saveReviewedJson } from "./save-reviewed-json";

export function BackupBatchPlanFile({ archive, listing, batch, onImport }: {
  archive: string; listing: BackupNote[]; batch: BackupBatchItem[];
  onImport: (items: BackupBatchItem[]) => boolean;
}) {
  const [review, setReview] = useState<{ mode: "export" | "import"; text: string; signature: string }>();
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const saveLock = useRef(false);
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
      setNotice("Review the exact metadata before saving.");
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
  async function apply() {
    if (!review || !confirmed || review.signature !== signature || latest.current !== signature || saveLock.current) return;
    try {
      if (review.mode === "export") {
        if (exportBackupPlan(batch, listing) !== review.text) throw new Error("The plan changed.");
        const ticket = ++generation.current;
        saveLock.current = true; setSaving(true); setConfirmed(false); setNotice("Opening the local save dialogue…");
        try {
          const saved = await saveReviewedJson("backup-plan", review.text);
          if (ticket !== generation.current) return;
          setNotice(saved ? "Reviewed plan saved as a new local JSON file." : "Save cancelled. No file was created.");
          if (saved) setReview(undefined);
        } catch {
          if (ticket === generation.current) setNotice("Save could not be confirmed. Check the chosen destination before retrying.");
        } finally {
          saveLock.current = false;
          if (ticket === generation.current) setSaving(false);
        }
        return;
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
    <p>Plans contain note paths, destination paths, sizes and hashes. They contain no note text or passphrase. Saving creates a new local file. Keep it private. Reopen only after authenticating the archive listing.</p>
    <button type="button" disabled={saving || !batch.length || !listing.length} onClick={previewExport}>Preview batch plan for saving</button>
    <label>Open local recovery plan<input type="file" accept=".json,application/json" disabled={saving || !listing.length}
      onChange={event => { const file = event.target.files?.[0]; event.target.value = ""; void choose(file); }} /></label>
    {review && review.signature !== signature && <p role="alert">The archive listing or batch changed. Preview the plan again.</p>}
    {review && review.signature === signature && <>
      <label>Exact plan metadata<textarea readOnly rows={8} className="document-preview" value={review.text} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={saving} onChange={event => setConfirmed(event.target.checked)} />
        I reviewed this exact metadata and its paths</label>
      <button type="button" disabled={saving || !confirmed} onClick={() => void apply()}>{review.mode === "export" ? "Save reviewed plan as a new file" : "Reopen reviewed plan"}</button>
    </>}
    {review && <button type="button" disabled={saving} onClick={() => { setReview(undefined); setConfirmed(false); }}>Discard plan preview</button>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
