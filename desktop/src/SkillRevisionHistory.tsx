import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireRetainedSkillVersion, requireSkillRevisionHistory, type SkillRevisionHistory as History } from "./skill-revision-history";
import SkillPortableExport from "./SkillPortableExport";
import { SkillRevisionRollback } from "./SkillRevisionRollback";

export default function SkillRevisionHistory({ name, connected, onStage, onChanged }: {
  name: string; connected: boolean; onStage: (name: string, digest: string) => Promise<void>; onChanged: () => void;
}) {
  const [history, setHistory] = useState<History>();
  const [preview, setPreview] = useState<{ name: string; sha256: string; content: string }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  async function load() {
    if (!connected || busy) return;
    setBusy(true); setPreview(undefined); setNotice("");
    try {
      setHistory(requireSkillRevisionHistory(await invoke<unknown>("backend_skill_revision_history", { name }), name));
    } catch { setHistory(undefined); setNotice("Local revision history could not be verified."); }
    finally { setBusy(false); }
  }
  async function inspect(version: string, digest: string) {
    if (!connected || busy) return;
    setBusy(true); setPreview(undefined); setNotice("");
    try {
      setPreview(requireRetainedSkillVersion(await invoke<unknown>("backend_skill_inspect", { name: version }), version, digest));
    } catch { setNotice("This retained version changed or is unavailable. Review its current package separately."); }
    finally { setBusy(false); }
  }
  async function stage() {
    if (!preview || !connected || busy) return;
    setBusy(true); setNotice("");
    try { await onStage(preview.name, preview.sha256); setPreview(undefined); }
    catch { setNotice("The retained version changed. Review its current package again."); setPreview(undefined); }
    finally { setBusy(false); }
  }
  return <section aria-label={`Revision history for ${name}`}>
    <SkillPortableExport name={name} connected={connected} />
    <button type="button" disabled={!connected || busy} onClick={() => void load()}>{history ? "Refresh revision history" : "Review revision history"}</button>
    {history && <>
      <p className="muted">Recorded direct revision links only. Earlier revisions may have no recorded link. These records do not retain copies of changed or deleted files.</p>
      {history.entries.length ? <ul>{history.entries.map((entry) => <li key={`${entry.name}:${entry.revision_sha256}`}>
        {entry.source_name} → {entry.name} · {new Date(entry.created * 1000).toLocaleString()}
        <small>Source SHA-256 {entry.source_sha256} · revision SHA-256 {entry.revision_sha256}</small>
        <button type="button" disabled={!connected || busy} onClick={() => void inspect(entry.source_name, entry.source_sha256)}>Review retained source</button>
        <button type="button" disabled={!connected || busy} onClick={() => void inspect(entry.name, entry.revision_sha256)}>Review retained revision</button>
        {entry.name === name && <SkillRevisionRollback name={name} connected={connected} onChanged={onChanged} />}
      </li>)}</ul> : <p>No direct revision links were recorded.</p>}
      {history.more && <p className="muted">Showing the 20 most recent direct links.</p>}
      <button type="button" disabled={busy} onClick={() => { setHistory(undefined); setPreview(undefined); setNotice(""); }}>Close history</button>
    </>}
    {preview && <section className="candidate" aria-label="Exact retained skill preview">
      <h4>{preview.name} · retained version</h4>
      <p>Manifest SHA-256 {preview.sha256}. This is the current file matching the recorded version.</p>
      <pre className="skill-file-preview">{preview.content}</pre>
      <button type="button" disabled={!connected || busy} onClick={() => void stage()}>Stage as a separate disabled draft</button>
      <button type="button" disabled={busy} onClick={() => setPreview(undefined)}>Discard version preview</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
