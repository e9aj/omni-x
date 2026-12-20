import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseFindingLineage, type FindingLineage } from "./guardian-finding-lineage";

export default function GuardianFindingLineage({ assessmentId, findingId, updated, disabled }: {
  assessmentId: string; findingId: string; updated: number; disabled: boolean;
}) {
  const [lineage, setLineage] = useState<FindingLineage | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current; setLineage(null); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [assessmentId, findingId, updated, disabled]);

  async function load() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setLineage(null); setNotice("");
    try {
      const raw = await invoke<unknown>("backend_security_workspace", { action: "finding_lineage", assessmentId,
        findingId, payload: { expected_updated: updated } });
      const result = parseFindingLineage(raw, assessmentId, findingId, updated);
      if (ticket === generation.current) setLineage(result);
    } catch {
      if (ticket === generation.current) setNotice("The saved lineage could not be confirmed. Refresh the assessment before trying again.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  return <section className="candidate" aria-label="Carry-forward lineage">
    <p className="muted">Inspect the saved source links locally. Entries show current metadata for each source, without notes or previous decisions. Links do not establish that a finding was verified.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void load()}>Inspect saved source lineage</button>
    {lineage && <>
      {lineage.ancestors.length ? <ol>{lineage.ancestors.map((row) => <li key={`${row.assessment_id}:${row.finding_id}`}>
        <strong>{row.assessment_title} · {row.title}</strong> · {row.severity} · {row.state.replaceAll("_", " ")}
        <br /><small>Finding {row.finding_id} · current revision {row.updated}</small>
      </li>)}</ol> : <p>No earlier source link is recorded.</p>}
      {lineage.truncated && <p role="status">The first 10 source links are shown. Earlier links were not inspected.</p>}
      <button type="button" onClick={() => setLineage(null)}>Hide lineage</button>
    </>}
    {notice && <p role="alert">{notice}</p>}
  </section>;
}
