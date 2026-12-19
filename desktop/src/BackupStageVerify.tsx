import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

export function BackupStageVerify({ connected }: { connected: boolean }) {
  const [archive, setArchive] = useState("");
  const [stage, setStage] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function verify(form: HTMLFormElement) {
    const field = form.elements.namedItem("verifyPassphrase") as HTMLInputElement;
    const passphrase = field.value;
    field.value = "";
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ stage_verified: boolean; writes_performed: boolean; live_cutover_supported: boolean;
        notes: number; database_bytes: number; encrypted_bytes: number }>("backend_backup_verify_stage", { archive, stage, passphrase });
      if (!result || result.stage_verified !== true || result.writes_performed !== false || result.live_cutover_supported !== false ||
          !Number.isSafeInteger(result.notes) || result.notes < 0 || result.notes > 1000 ||
          !Number.isSafeInteger(result.database_bytes) || result.database_bytes < 0 || result.database_bytes > 50_000_000 ||
          !Number.isSafeInteger(result.encrypted_bytes) || result.encrypted_bytes <= 0 || result.encrypted_bytes > 70_000_100) {
        throw new Error("Invalid verification receipt.");
      }
      setNotice(`Exact stage matched the authenticated archive. Brain notes: ${result.notes}; database bytes: ${result.database_bytes}. No files were restored or changed.`);
    } catch { setNotice("The existing stage could not be verified. Check the archive, passphrase and directory. No recovery was performed."); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Verify an existing recovery directory">
    <h4>Verify an existing recovery directory</h4>
    <p>Compare the exact staged database and Brain notes with the authenticated archive after an interrupted or earlier restore. This read-only check does not activate the stage or verify a rollback archive.</p>
    <form onSubmit={(event) => { event.preventDefault(); if (connected && !busy) void verify(event.currentTarget); }}>
      <fieldset disabled={busy} onChange={() => setNotice("")}>
        <label>Encrypted archive path<input required maxLength={400} value={archive} onChange={(event) => setArchive(event.target.value)} /></label>
        <label>Existing recovery directory<input required maxLength={400} value={stage} onChange={(event) => setStage(event.target.value)} /></label>
        <label>Archive passphrase<input required name="verifyPassphrase" type="password" autoComplete="off" minLength={12} maxLength={1024} /></label>
      </fieldset>
      <button type="submit" disabled={!connected || busy}>{busy ? "Verifying locally…" : "Verify existing stage"}</button>
    </form>
    <p role="status">{notice}</p>
  </section>;
}
