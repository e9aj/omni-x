import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireSkillLifecyclePage, type SkillLifecyclePage } from "./skill-lifecycle-history";

export default function SkillLifecycleHistory({ name, connected, busy, onInspect }: {
  name: string; connected: boolean; busy: boolean; onInspect: (name: string, digest: string) => Promise<void>;
}) {
  const [page, setPage] = useState<SkillLifecyclePage>();
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current;
    setPage(undefined); setLoading(false); setNotice("");
    return () => { ++generation.current; };
  }, [name, connected]);

  async function load(before: number | null = null) {
    if (!connected || busy || loading) return;
    const ticket = ++generation.current;
    setLoading(true); setNotice("");
    try {
      const value = requireSkillLifecyclePage(await invoke<unknown>("backend_skill_lifecycle_history", { name, before }), name, before);
      if (ticket === generation.current) setPage(value);
    } catch {
      if (ticket === generation.current) setNotice("Switch history is unavailable. Refresh to review the newest records.");
    } finally { if (ticket === generation.current) setLoading(false); }
  }

  return <section aria-label={`Recorded skill switches for ${name}`}>
    <button type="button" disabled={!connected || busy || loading} onClick={() => void load()}>
      {page ? "Refresh switch history" : "Review switch history"}
    </button>
    {page && <>
      <p className="muted">Recorded switches only. These records do not prove the current files or grant permission to enable them.</p>
      {page.before !== null && <p className="muted">Showing an older page.</p>}
      {page.entries.length ? <ul>{page.entries.map((entry) => <li key={entry.id}>
        <strong>{entry.event === "revision-activated" ? "Revision activated" : "Revision rolled back"}</strong>
        {" · "}{new Date(entry.created * 1000).toLocaleString()}
        <small>{entry.source_name} · {entry.source_sha256}</small>
        <small>{entry.revision_name} · {entry.revision_sha256}</small>
        <small>Lineage record {entry.lineage_event_id} · review {entry.review_sha256}</small>
        <button type="button" disabled={!connected || busy || loading} onClick={() => void onInspect(entry.source_name, entry.source_sha256)}>Review retained source</button>
        <button type="button" disabled={!connected || busy || loading} onClick={() => void onInspect(entry.revision_name, entry.revision_sha256)}>Review retained revision</button>
      </li>)}</ul> : <p>No switches were recorded for this skill.</p>}
      {page.more && page.next_before !== null && <button type="button" disabled={!connected || busy || loading} onClick={() => void load(page.next_before)}>Review older switches</button>}
      {page.before !== null && <button type="button" disabled={!connected || busy || loading} onClick={() => void load()}>Return to newest switches</button>}
      <button type="button" disabled={loading} onClick={() => { setPage(undefined); setNotice(""); }}>Close switch history</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
