import { useEffect, useRef, useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseSessionDifferences, type SessionDifferences } from "./backup-session-differences";

export function BackupSessionDifferences({ connected }: { connected: boolean }) {
  const [archive, setArchive] = useState("");
  const [result, setResult] = useState<SessionDifferences>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const password = useRef<HTMLInputElement>(null);
  const generation = useRef(0);
  const live = useRef({ archive, connected });
  live.current = { archive, connected };
  useEffect(() => {
    generation.current++; setResult(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [archive, connected]);

  async function compare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const requested = Number(((event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null)?.value ?? "-1");
    const offset = requested === -1 ? 0 : requested;
    const passphrase = password.current?.value ?? "";
    if (!connected || busy || !archive.trim() || passphrase.length < 12 ||
        !Number.isSafeInteger(requested) || requested < -1 || !Number.isSafeInteger(offset) || offset < 0 ||
        offset % 50 || (requested !== -1 && !result)) return;
    if (password.current) password.current.value = "";
    const binding = requested !== -1 && result ? { archive_sha256: result.archive_sha256, current_sha256: result.current_sha256 } : undefined;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && live.current.connected && live.current.archive === archive;
    setBusy(true); setNotice("");
    try {
      const raw = await invoke<unknown>("backend_backup_session_differences", {
        archive: archive.trim(), passphrase, offset,
        ...(binding ? { archiveSha256: binding.archive_sha256, currentSha256: binding.current_sha256 } : {}),
      });
      const checked = parseSessionDifferences(raw, offset, binding);
      if (current()) { setResult(checked); setNotice("Authenticated title comparison complete. No data was changed."); }
    } catch {
      if (current()) { setResult(undefined); setNotice("The archive or current snapshot could not be verified. Start a new comparison. No data was changed."); }
    } finally { if (current()) setBusy(false); }
  }
  return <section className="candidate" aria-label="Review backed-up session titles">
    <h4>Review session title differences</h4>
    <p>Authenticate an encrypted archive and compare its session titles with the current local database. Titles may contain private information and are shown only after you request this review. Messages and identifiers are excluded. This cannot restore or change records.</p>
    <form onSubmit={event => void compare(event)}>
      <fieldset disabled={busy}>
        <label>Encrypted archive path<input required maxLength={400} value={archive} onChange={event => {
          setResult(undefined); setNotice(""); setArchive(event.target.value);
          if (password.current) password.current.value = "";
        }} /></label>
        <label>Archive passphrase<input ref={password} required type="password" autoComplete="off" minLength={12} maxLength={1024} /></label>
      </fieldset>
      <button type="submit" value="-1" disabled={!connected || busy || !archive.trim()}>Compare session titles</button>
      {result && result.offset > 0 && <button type="submit" value={result.offset - 50} disabled={!connected || busy}>Previous titles</button>}
      {result && result.next_offset !== null && <button type="submit" value={result.next_offset} disabled={!connected || busy}>Next titles</button>}
    </form>
    <p role="status">{notice}</p>
    {connected && result && <>
      <p>Current only {result.counts.current_only} · archive only {result.counts.recovered_only} · changed title {result.counts.different} · same title {result.counts.same}</p>
      <p className="muted">Titles are shown up to 160 characters. Unsafe or empty titles are unavailable. Enter the passphrase again for each page. A changed database or archive requires a fresh comparison.</p>
      <ol start={result.offset + 1}>{result.changes.map((row, index) => <li key={result.offset + index}>
        {row.state.replace("_", " ")} · current {row.state === "recovered_only" ? "absent" : row.current_title ?? "unavailable"} · archive {row.state === "current_only" ? "absent" : row.recovered_title ?? "unavailable"}
      </li>)}</ol>
      <button type="button" disabled={busy} onClick={() => { setResult(undefined); setNotice("Comparison cleared."); if (password.current) password.current.value = ""; }}>Clear title comparison</button>
    </>}
  </section>;
}
