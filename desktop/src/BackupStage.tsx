import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type StageResult = { stage_verified: boolean; live_cutover_supported: boolean; writes_confined_to_new_stage: boolean };

export function BackupStage({ connected }: { connected: boolean }) {
  const [archive, setArchive] = useState("");
  const [destination, setDestination] = useState("");
  const [reviewing, setReviewing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [finished, setFinished] = useState(false);
  const [notice, setNotice] = useState("");

  async function restore(form: HTMLFormElement) {
    const field = form.elements.namedItem("stagePassphrase") as HTMLInputElement;
    const passphrase = field.value;
    field.value = "";
    setBusy(true);
    setNotice("");
    try {
      const result = await invoke<StageResult>("backend_backup_stage", { archive, destination, passphrase, confirmed: true });
      setNotice(result.stage_verified && result.writes_confined_to_new_stage
        ? "Private recovery directory created and verified. Live data was not replaced."
        : "Recovery directory could not be verified. Inspect the new directory before retrying.");
    } catch {
      setNotice("Recovery could not be completed or verified. Inspect the selected new directory if it exists before retrying. Live data was not replaced.");
    } finally {
      setBusy(false);
      setFinished(true);
    }
  }

  return <section className="candidate" aria-label="Restore to a new private directory">
    <h4>Restore to a new private directory</h4>
    <p>Creates a separate plaintext recovery copy of the database and Brain Markdown notes. Choose a new directory outside the live OMNI-X data and Brain directories. Credentials, attachments, history and WebView profiles are excluded. No live cutover is performed.</p>
    {!reviewing ? <form onSubmit={(event) => { event.preventDefault(); setNotice(""); setFinished(false); setReviewing(true); }}>
      <label>Encrypted archive path<input required maxLength={400} value={archive} onChange={(event) => setArchive(event.target.value)} /></label>
      <label>New private directory path<input required maxLength={400} value={destination} onChange={(event) => setDestination(event.target.value)} /></label>
      <button type="submit" disabled={!connected}>Review restore destination</button>
    </form> : <form onSubmit={(event) => { event.preventDefault(); if (connected && !busy && !finished) void restore(event.currentTarget); }}>
      <p>Archive: {archive}</p><p>New directory: {destination}</p>
      {!finished && <fieldset disabled={busy}>
        <label>Archive passphrase<input required type="password" name="stagePassphrase" autoComplete="off" minLength={12} maxLength={1024} /></label>
        <label className="checkbox-row"><input required type="checkbox" /> I authorise creation of this new private recovery directory.</label>
      </fieldset>}
      {!finished && <button type="submit" disabled={!connected || busy}>{busy ? "Creating and verifying…" : "Create and verify recovery directory"}</button>}
      <button type="button" disabled={busy} onClick={() => { setReviewing(false); setFinished(false); }}>{finished ? "Start another restore" : "Back to destination"}</button>
    </form>}
    <p role="status">{notice}</p>
  </section>;
}
