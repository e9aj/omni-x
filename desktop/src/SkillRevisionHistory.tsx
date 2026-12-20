import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireRetainedSkillVersion, requireSkillRevisionHistory, type SkillRevisionHistory as History } from "./skill-revision-history";
import SkillPortableExport from "./SkillPortableExport";
import { SkillRevisionRollback } from "./SkillRevisionRollback";
import { SkillRevisionActivation } from "./SkillRevisionActivation";
import SkillLifecycleHistory from "./SkillLifecycleHistory";

export default function SkillRevisionHistory({ name, connected, onStage, onChanged }: {
  name: string; connected: boolean; onStage: (name: string, digest: string) => Promise<void>; onChanged: () => void;
}) {
  const [history, setHistory] = useState<History>();
  const [preview, setPreview] = useState<{ name: string; sha256: string; content: string }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current;
    setHistory(undefined); setPreview(undefined); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [name, connected]);

  async function load(before: number | null = null) {
    if (!connected || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setPreview(undefined); setNotice("");
    try {
      const page = requireSkillRevisionHistory(await invoke<unknown>("backend_skill_revision_history", { name, before }), name, before);
      if (ticket === generation.current) setHistory(page);
    } catch {
      if (ticket === generation.current) setNotice("This history page is unavailable. Refresh to return to the newest records.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  async function inspect(version: string, digest: string) {
    if (!connected || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setPreview(undefined); setNotice("");
    try {
      const value = requireRetainedSkillVersion(await invoke<unknown>("backend_skill_inspect", { name: version }), version, digest);
      if (ticket === generation.current) setPreview(value);
    } catch {
      if (ticket === generation.current) setNotice("This retained version changed or is unavailable. Review its current package separately.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  async function stage() {
    if (!preview || !connected || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("");
    try { await onStage(preview.name, preview.sha256); if (ticket === generation.current) setPreview(undefined); }
    catch {
      if (ticket === generation.current) { setNotice("The retained version changed. Review its current package again."); setPreview(undefined); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  return <section aria-label={`Revision history for ${name}`}>
    <SkillPortableExport name={name} connected={connected} />
    <SkillLifecycleHistory name={name} connected={connected} busy={busy} onInspect={inspect} />
    <button type="button" disabled={!connected || busy} onClick={() => void load()}>{history ? "Refresh revision history" : "Review revision history"}</button>
    {history && <>
      <p className="muted">Recorded direct revision links only. Earlier revisions may have no recorded link. These records do not retain copies of changed or deleted files. Use the reviewed switch to replace an enabled parent with its disabled revision.</p>
      {history.before !== null && <p className="muted">Showing an older page.</p>}
      {history.entries.length ? <ul>{history.entries.map((entry) => <li key={entry.id}>
        {entry.source_name} → {entry.name} · {new Date(entry.created * 1000).toLocaleString()}
        <small>Source SHA-256 {entry.source_sha256} · revision SHA-256 {entry.revision_sha256}</small>
        <button type="button" disabled={!connected || busy} onClick={() => void inspect(entry.source_name, entry.source_sha256)}>Review retained source</button>
        <button type="button" disabled={!connected || busy} onClick={() => void inspect(entry.name, entry.revision_sha256)}>Review retained revision</button>
        {entry.name === name && <>
          <SkillRevisionActivation name={name} connected={connected} onChanged={onChanged} />
          <SkillRevisionRollback name={name} connected={connected} onChanged={onChanged} />
        </>}
      </li>)}</ul> : <p>No direct revision links were recorded.</p>}
      {history.more && history.next_before !== null && <button type="button" disabled={!connected || busy} onClick={() => void load(history.next_before)}>Review older links</button>}
      {history.before !== null && <button type="button" disabled={!connected || busy} onClick={() => void load()}>Return to newest links</button>}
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
