import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { auditMigrationBatch, type MigrationBatchAudit as Audit, type MigrationBatchReceipt } from "./migration-batch-audit";

const LABELS: Record<Audit["state"], string> = {
  exact: "Exact reviewed text", different: "Saved note differs", missing: "Saved note missing",
  source_unverified: "Original source could not be verified", note_unavailable: "Saved note could not be checked",
};

export default function MigrationBatchAudit({ sourcePath, sourceHash, receipts, disabled }: {
  sourcePath: string; sourceHash: string; receipts: MigrationBatchReceipt[]; disabled: boolean;
}) {
  const context = JSON.stringify([sourcePath, sourceHash, receipts]);
  const live = useRef({ context, disabled });
  live.current = { context, disabled };
  const generation = useRef(0);
  const [results, setResults] = useState<Audit[]>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    generation.current++; setResults(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [context]);
  async function check() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && live.current.context === context && !live.current.disabled;
    setBusy(true); setResults(undefined); setNotice("Verifying original source and saved notes locally…");
    try {
      const result = await auditMigrationBatch(sourcePath, sourceHash, receipts,
        (path, id, sha256) => invoke("backend_brain_inspect_conversation", { path, conversationId: id, sourceSha256: sha256 }),
        (path) => invoke("backend_brain_note", { path }), current);
      if (!current()) return;
      setResults(result); setNotice("Read-only batch check finished. No note or recovery lock changed.");
    } catch {
      if (current()) setNotice("The batch could not be checked. Reinspect the original export and retry.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Verify this imported batch again</summary>
    <p>Reopen the exact local export and compare each saved Brain note against its reviewed fingerprint. This check is read-only and does not release recovery locks. The batch receipts are available in this view only.</p>
    <button type="button" disabled={disabled || busy || !receipts.length} onClick={() => void check()}>{busy ? "Checking locally…" : "Check all imported notes"}</button>
    {results && <ul>{results.map((item) => <li key={item.path}>{item.path} · {LABELS[item.state]}</li>)}</ul>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
