import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { BackupStage } from "./BackupStage";
import { BackupExport } from "./BackupExport";
import { BackupNoteRecovery } from "./BackupNoteRecovery";
import { BackupStageVerify } from "./BackupStageVerify";
import { BackupStageDiagnosis } from "./BackupStageDiagnosis";
import { BackupRekey } from "./BackupRekey";
import { BackupArchiveComparison } from "./BackupArchiveComparison";
import { BackupSessionDifferences } from "./BackupSessionDifferences";

type Review = {
  comparison: {
    database_counts: Record<string, { current: number; recovered: number }>;
    database_records: Record<string, { available: boolean; fields: string[]; current_only?: number; recovered_only?: number; same?: number; different?: number }>;
    notes: Record<string, number>;
  };
  excluded: string[];
  rollback_prerequisites: string[];
  rollback_receipt?: { stage_verified: boolean; rollback_matches_current_snapshot?: boolean };
};

export function BackupReview({ connected }: { connected: boolean }) {
  const [archive, setArchive] = useState("");
  const [stage, setStage] = useState("");
  const [rollback, setRollback] = useState("");
  const [result, setResult] = useState<Review>();
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  async function review(form: HTMLFormElement) {
    const fields = new FormData(form);
    const passphrase = String(fields.get("passphrase") ?? "");
    const rollbackPassphrase = String(fields.get("rollbackPassphrase") ?? "");
    const inputs = form.querySelectorAll<HTMLInputElement>('input[type="password"]');
    inputs.forEach((input) => { input.value = ""; });
    setBusy(true);
    setResult(undefined);
    setStatus("");
    try {
      const response = await invoke<Review>("backend_backup_review", {
        archive, stage, passphrase,
        ...(rollback ? { rollback, rollbackPassphrase } : {}),
      });
      setResult(response);
      setStatus("Local review complete. No live data was modified.");
    } catch {
      setStatus("Recovery review failed. Check the paths, passphrases and staged data. No live data was modified.");
    } finally { setBusy(false); }
  }
  const changed = () => { setResult(undefined); setStatus(""); };
  return <section aria-label="Portable recovery review">
    <h3>Portable recovery review</h3>
    <BackupExport connected={connected} />
    <BackupRekey connected={connected} />
    <BackupArchiveComparison connected={connected} />
    <BackupSessionDifferences connected={connected} />
    <BackupStage connected={connected} />
    <BackupStageVerify connected={connected} />
    <BackupStageDiagnosis connected={connected} />
    <BackupNoteRecovery connected={connected} />
    <p>Review an existing offline stage created with the portable backup command. This review compares local data and never replaces it. Credentials, attachments, history and WebView profiles are excluded.</p>
    <form onSubmit={(event) => { event.preventDefault(); if (connected && !busy) void review(event.currentTarget); }} onChange={changed}>
      <fieldset disabled={busy}>
      <label>Encrypted archive path<input required maxLength={400} value={archive} onChange={(event) => setArchive(event.target.value)} /></label>
      <label>Offline stage directory<input required maxLength={400} value={stage} onChange={(event) => setStage(event.target.value)} /></label>
      <label>Archive passphrase<input required type="password" name="passphrase" autoComplete="off" minLength={12} maxLength={1024} /></label>
      <label>Separate rollback archive path (optional)<input maxLength={400} value={rollback} onChange={(event) => setRollback(event.target.value)} /></label>
      {rollback && <label>Rollback passphrase<input required type="password" name="rollbackPassphrase" autoComplete="off" minLength={12} maxLength={1024} /></label>}
      </fieldset>
      <button disabled={!connected || busy} type="submit">{busy ? "Reviewing locally…" : "Review recovery locally"}</button>
    </form>
    <p role="status">{status}</p>
    {result && <div><h4>Verified recovery comparison</h4>
      {Object.entries(result.comparison.database_counts).map(([name, counts]) => <p key={name}>{name} · current {counts.current}, recovered {counts.recovered}</p>)}
      <h5>Record differences</h5>
      <p>Records are matched by local ID using only the listed fields. Record contents and IDs are not displayed.</p>
      {Object.entries(result.comparison.database_records).map(([name, record]) => <p key={name}>
        {name} · {record.available
          ? `current only ${record.current_only}, recovered only ${record.recovered_only}, same ${record.same}, different ${record.different}`
          : "comparison unavailable due to row limit or invalid identity"}
        { ` · Compared fields: ${record.fields.join(", ")}` }
      </p>)}
      <p>Brain notes · {Object.entries(result.comparison.notes).map(([name, count]) => `${name}: ${count}`).join(" · ")}</p>
      <p>Excluded: {result.excluded.join(", ")}</p>
      <p>{result.rollback_receipt?.stage_verified
        ? result.rollback_receipt.rollback_matches_current_snapshot
          ? "Rollback archive matches the current database snapshot and Brain notes."
          : "Rollback archive authenticated, but does not match the current data snapshot. Create and verify a fresh rollback export."
        : "Rollback archive has not been verified."}</p>
      {result.rollback_receipt && <p>Comparison is point-in-time. Later changes require another verification.</p>}
      <ul>{result.rollback_prerequisites.map((item) => <li key={item}>{item}</li>)}</ul>
    </div>}
  </section>;
}
