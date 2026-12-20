import { useRef, useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseArchiveComparison, type ArchiveComparison } from "./backup-archive-comparison";

export function BackupArchiveComparison({ connected }: { connected: boolean }) {
  const [archiveA, setArchiveA] = useState("");
  const [archiveB, setArchiveB] = useState("");
  const [comparison, setComparison] = useState<ArchiveComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const passwordA = useRef<HTMLInputElement>(null);
  const passwordB = useRef<HTMLInputElement>(null);

  async function compare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const offset = Number(submitter?.value ?? "0");
    const a = passwordA.current?.value ?? "", b = passwordB.current?.value ?? "";
    if (!connected || busy || !archiveA.trim() || !archiveB.trim() || a.length < 12 || b.length < 12 ||
        !Number.isSafeInteger(offset) || offset < 0 || offset % 50 || (offset > 0 && !comparison)) return;
    if (passwordA.current) passwordA.current.value = "";
    if (passwordB.current) passwordB.current.value = "";
    const binding = comparison ? { sha256_a: comparison.sha256_a, sha256_b: comparison.sha256_b } : undefined;
    setBusy(true); setNotice("");
    try {
      const raw = await invoke<unknown>("backend_backup_compare", {
        archiveA: archiveA.trim(), archiveB: archiveB.trim(), passphraseA: a, passphraseB: b,
        offset, ...(binding ? { sha256A: binding.sha256_a, sha256B: binding.sha256_b } : {}),
      });
      setComparison(parseArchiveComparison(raw, offset, binding));
      setNotice("Authenticated local comparison complete. Enter both passphrases again to view another page.");
    } catch {
      setComparison(undefined);
      setNotice("The archives could not be authenticated or changed since review. Start a new comparison. No files were changed.");
    } finally { setBusy(false); }
  }

  function reset() { setComparison(undefined); setNotice(""); }
  return <section className="candidate" aria-label="Compare encrypted archives">
    <h4>Compare encrypted archives</h4>
    <p>Authenticate two local archives and compare their Brain note metadata and database bytes. This creates no files and does not compare individual database records.</p>
    <form onSubmit={(event) => void compare(event)}>
      <fieldset disabled={busy}>
        <label>First encrypted archive path<input required maxLength={400} value={archiveA} onChange={(event) => { setArchiveA(event.target.value); reset(); }} /></label>
        <label>Second encrypted archive path<input required maxLength={400} value={archiveB} onChange={(event) => { setArchiveB(event.target.value); reset(); }} /></label>
        <label>First archive passphrase<input ref={passwordA} required type="password" autoComplete="off" minLength={12} maxLength={1024} /></label>
        <label>Second archive passphrase<input ref={passwordB} required type="password" autoComplete="off" minLength={12} maxLength={1024} /></label>
      </fieldset>
      <button type="submit" value="0" disabled={!connected || busy}>{busy ? "Comparing locally…" : "Compare archives"}</button>
      {comparison && <>
        {comparison.offset > 0 && <button type="submit" value={comparison.offset - 50} disabled={!connected || busy}>Previous differences</button>}
        {comparison.next_offset !== null && <button type="submit" value={comparison.next_offset} disabled={!connected || busy}>Next differences</button>}
      </>}
    </form>
    <p role="status">{notice}</p>
    {comparison && <div>
      <p>Database bytes {comparison.database_bytes_equal ? "match" : "differ"}.</p>
      <p>Notes · first only {comparison.counts.only_a} · second only {comparison.counts.only_b} · different {comparison.counts.different} · same {comparison.counts.same}</p>
      <p>Differences shown from {comparison.offset + (comparison.changes.length ? 1 : 0)} · {comparison.changes.length} on this page</p>
      <ul>{comparison.changes.map((item) => <li key={item.path}>{item.path} · {item.state.replace("_", " ")} · bytes {item.bytes_a ?? "—"} / {item.bytes_b ?? "—"}</li>)}</ul>
      <button type="button" onClick={reset}>Clear comparison</button>
    </div>}
  </section>;
}
