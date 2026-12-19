import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { checkMigrationImport, type MigrationDestinationResult, type MigrationPreflightTarget } from "./migration-import-preflight";

export default function MigrationImportPreflight({ path, source, targets, disabled, reviewLabel, onReview }: {
  path: string; source: string; targets: MigrationPreflightTarget[]; disabled: boolean; reviewLabel: string; onReview: () => void;
}) {
  const context = JSON.stringify([path, source, targets]);
  const latest = useRef({ context, disabled });
  latest.current = { context, disabled };
  const generation = useRef(0);
  const [results, setResults] = useState<{ context: string; entries: MigrationDestinationResult[] }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    generation.current++; setResults(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [context]);
  const checked = results?.context === context ? results.entries : undefined;
  const ready = !!checked && checked.length === targets.length && checked.every((entry) => entry.state === "missing");
  async function check() {
    if (disabled || busy || !targets.length) return;
    const ticket = ++generation.current;
    const isCurrent = () => ticket === generation.current && latest.current.context === context && !latest.current.disabled;
    setBusy(true); setResults(undefined); setNotice("Rechecking the exact source and intended Brain destinations…");
    try {
      const entries = await checkMigrationImport(path, source, targets,
        (sourcePath, id, sha256) => invoke("backend_brain_inspect_conversation", { path: sourcePath, conversationId: id, sourceSha256: sha256 }),
        (destination) => invoke("backend_brain_note", { path: destination }), isCurrent);
      if (isCurrent()) {
        setResults({ context, entries });
        setNotice(entries.every((entry) => entry.state === "missing") ? "All intended destinations are currently absent. No notes were created." : "Some destinations could not be used. Change the destination or resolve the conflict, then check again.");
      }
    } catch (error) {
      if (isCurrent()) setNotice(error instanceof Error ? error.message : "The source could not be verified. Reinspect the export.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  if (!targets.length) return <p role="status">Choose a valid, unique destination for every reviewed conversation before checking the plan.</p>;
  return <section className="candidate" aria-label="Check import source and destinations">
    <h4>Check source and destinations</h4>
    <p className="muted">Recheck the exact reviewed source notes and whether each intended Brain path is currently free. This read-only check creates nothing. Paths are checked again before creation.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void check()}>{busy ? "Checking locally…" : "Check exact import plan"}</button>
    {checked && <ul>{checked.map((entry) => <li key={entry.destination}>{entry.destination} · {entry.state === "missing" ? "currently absent" : entry.state === "exists" ? "already exists" : "could not be checked"}</li>)}</ul>}
    {ready && <button type="button" disabled={disabled || busy} onClick={() => { if (!latest.current.disabled && latest.current.context === context) onReview(); }}>{reviewLabel}</button>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
