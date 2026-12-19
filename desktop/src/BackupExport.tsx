import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

export function BackupExport({ connected }: { connected: boolean }) {
  const [destination, setDestination] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  async function exportArchive(form: HTMLFormElement) {
    const fields = new FormData(form);
    const password = String(fields.get("exportPassphrase") ?? "");
    const confirmation = String(fields.get("confirmPassphrase") ?? "");
    const inputs = form.querySelectorAll<HTMLInputElement>('input[type="password"]');
    inputs.forEach((input) => { input.value = ""; });
    if (password !== confirmation) {
      setNotice("Passphrases differ. Enter both again.");
      return;
    }
    setBusy(true);
    setNotice("");
    try {
      const result = await invoke<{ export_verified: boolean; notes: number }>("backend_backup_export", {
        destination, passphrase: password, confirmed: true,
      });
      setNotice(result.export_verified ? `Encrypted export created and authenticated. Brain notes: ${result.notes}.`
        : "Export verification failed. Inspect the selected new file before retrying.");
    } catch {
      setNotice("Export could not be completed or verified. Inspect the selected file if it exists before retrying.");
    } finally { setBusy(false); }
  }

  return <section className="candidate" aria-label="Create encrypted portable export">
    <h4>Create encrypted portable export</h4>
    <p>Creates a new encrypted file containing the local SQLite snapshot and Brain Markdown notes. Credentials, attachments, history and WebView profiles are excluded. The included data may still contain sensitive information. Keep the passphrase safe. It cannot be recovered here.</p>
    <form onSubmit={(event) => { event.preventDefault(); if (connected && !busy) void exportArchive(event.currentTarget); }}>
      <fieldset disabled={busy}>
        <label>New encrypted file path<input required maxLength={400} value={destination} onChange={(event) => { setDestination(event.target.value); setNotice(""); }} /></label>
        <label>Export passphrase<input required name="exportPassphrase" type="password" autoComplete="off" minLength={12} maxLength={1024} /></label>
        <label>Confirm passphrase<input required name="confirmPassphrase" type="password" autoComplete="off" minLength={12} maxLength={1024} /></label>
        <label className="checkbox-row"><input required type="checkbox" /> I authorise creation of this new encrypted file.</label>
      </fieldset>
      <button type="submit" disabled={!connected || busy}>{busy ? "Creating and verifying…" : "Create and verify encrypted export"}</button>
    </form>
    <p role="status">{notice}</p>
  </section>;
}
