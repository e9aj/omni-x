import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Preview = { archive_sha256: string; notes: number; database_bytes: number; encrypted_bytes: number };
type Receipt = Preview & { new_archive_sha256: string; export_verified: boolean; original_preserved: boolean };
const digest = /^[a-f0-9]{64}$/;
function validPreview(value: Preview) {
  return !!value && digest.test(value.archive_sha256) && Number.isSafeInteger(value.notes) && value.notes >= 0 && value.notes <= 1000 &&
    Number.isSafeInteger(value.database_bytes) && value.database_bytes > 0 && value.database_bytes <= 50_000_000 &&
    Number.isSafeInteger(value.encrypted_bytes) && value.encrypted_bytes > 0 && value.encrypted_bytes <= 70_000_100;
}

export function BackupRekey({ connected }: { connected: boolean }) {
  const [archive, setArchive] = useState("");
  const [destination, setDestination] = useState("");
  const [preview, setPreview] = useState<Preview>();
  const [busy, setBusy] = useState(false);
  const [attempted, setAttempted] = useState(false);
  const [notice, setNotice] = useState("");
  const oldField = useRef<HTMLInputElement>(null);
  const newField = useRef<HTMLInputElement>(null);
  const confirmField = useRef<HTMLInputElement>(null);
  const operation = useRef(0);

  function clearPasswords() {
    for (const field of [oldField.current, newField.current, confirmField.current]) if (field) field.value = "";
  }
  async function inspect() {
    const oldPassphrase = oldField.current?.value ?? "";
    clearPasswords();
    if (!connected || busy || !archive.trim() || oldPassphrase.length < 12) return;
    const ticket = ++operation.current;
    setBusy(true); setPreview(undefined); setNotice("");
    try {
      const result = await invoke<Preview & { writes_performed: boolean; original_preserved: boolean }>("backend_backup_rekey", {
        action: "preview", archive: archive.trim(), oldPassphrase,
      });
      if (!validPreview(result) || result.writes_performed !== false || result.original_preserved !== true) throw new Error();
      if (ticket === operation.current) { setPreview(result); setNotice("Archive authenticated locally. Review the destination before creating a new encrypted copy."); }
    } catch { if (ticket === operation.current) setNotice("The archive could not be authenticated. Nothing was created."); }
    finally { if (ticket === operation.current) setBusy(false); }
  }
  async function create() {
    const oldPassphrase = oldField.current?.value ?? "";
    const newPassphrase = newField.current?.value ?? "";
    const confirmation = confirmField.current?.value ?? "";
    clearPasswords();
    if (!connected || busy || attempted || !preview || !destination.trim() || !archive.trim()) return;
    if (oldPassphrase.length < 12 || newPassphrase.length < 12 || newPassphrase !== confirmation || newPassphrase === oldPassphrase) {
      setNotice("Enter the original passphrase and matching, different new passphrases."); return;
    }
    setBusy(true); setAttempted(true); setNotice("");
    try {
      const result = await invoke<Receipt>("backend_backup_rekey", {
        action: "create", archive: archive.trim(), destination: destination.trim(), oldPassphrase, newPassphrase,
        archiveSha256: preview.archive_sha256, confirmed: true,
      });
      if (!validPreview({ ...result, archive_sha256: preview.archive_sha256 }) || result.export_verified !== true ||
          result.original_preserved !== true || !digest.test(result.new_archive_sha256) ||
          result.notes !== preview.notes || result.database_bytes !== preview.database_bytes) throw new Error();
      setNotice(`New encrypted copy verified. SHA-256 ${result.new_archive_sha256}. The original remains usable with its original passphrase.`);
      setPreview(undefined);
    } catch {
      setNotice("The new copy could not be confirmed. Inspect the chosen destination before starting another rotation. The original was not modified.");
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Rotate portable archive passphrase">
    <h4>Rotate an archive passphrase</h4>
    <p>Create a separately verified encrypted copy using a new passphrase. The original remains usable with its original passphrase. No live data is changed. Keep both passphrases private.</p>
    <fieldset disabled={!connected || busy}>
      <label>Existing encrypted archive<input maxLength={400} value={archive} onChange={event => {
        operation.current++; setArchive(event.target.value); setPreview(undefined); setAttempted(false); setNotice(""); clearPasswords();
      }} /></label>
      <label>Original passphrase<input ref={oldField} type="password" autoComplete="off" maxLength={1024} /></label>
      <button type="button" disabled={attempted || !archive.trim()} onClick={() => void inspect()}>Authenticate archive for review</button>
      {preview && <>
        <p>Authenticated archive SHA-256 <code>{preview.archive_sha256}</code> · {preview.notes} Brain notes · {preview.database_bytes} database bytes.</p>
        <label>New encrypted file path<input maxLength={400} value={destination} onChange={event => { setDestination(event.target.value); setNotice(""); }} /></label>
        <label>New passphrase<input ref={newField} type="password" autoComplete="off" maxLength={1024} /></label>
        <label>Confirm new passphrase<input ref={confirmField} type="password" autoComplete="off" maxLength={1024} /></label>
        <button type="button" disabled={attempted || !destination.trim() || destination.trim() === archive.trim()} onClick={() => {
          if (window.confirm("Create a new encrypted copy at the displayed destination? The original will remain usable.")) void create();
        }}>Create and verify new encrypted copy</button>
      </>}
      {(preview || attempted) && <button type="button" onClick={() => {
        operation.current++; setPreview(undefined); setAttempted(false); setNotice(""); clearPasswords();
      }}>Clear review and start again</button>}
    </fieldset>
    <p role="status">{notice}</p>
  </section>;
}
