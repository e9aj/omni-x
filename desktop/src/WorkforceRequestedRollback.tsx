import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Workforce, WorkforceHistory, WorkforceVersion } from "./WorkforceEditor";
import { parseRequestedRollback } from "./workforce-requested-rollback";

const hash = (v: unknown): v is string => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);

function validVersion(v: WorkforceVersion | undefined): v is WorkforceVersion {
  return !!v && hash(v.revision) && typeof v.name === "string" && typeof v.shared_context === "string" &&
    Array.isArray(v.tasks) && v.tasks.length >= 1 && v.tasks.length <= 3 && v.tasks.every(t => t &&
      typeof t.role === "string" && typeof t.prompt === "string" &&
      (t.allowed_tools == null || Array.isArray(t.allowed_tools) && t.allowed_tools.every(tool => typeof tool === "string")));
}

export function WorkforceRequestedRollback({ value, proposalId, revision }: {
  value: unknown; proposalId: string; revision: string;
}) {
  const r = parseRequestedRollback(value, proposalId, revision);
  const [preview, setPreview] = useState<{ binding: string; source: WorkforceVersion; applied: WorkforceVersion }>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function inspect() {
    if (!r || busy) return;
    setBusy(true); setPreview(undefined); setConfirmed(false); setNotice("");
    try {
      const history = await invoke<WorkforceHistory>("backend_workforce_history", { id: r.workforce_id });
      const source = history.versions.find(v => v.revision === r.source_revision);
      const applied = history.versions.find(v => v.revision === r.applied_revision);
      if (history.team_id !== r.workforce_id || history.current_revision !== revision || !validVersion(source) || !validVersion(applied)) throw new Error();
      setPreview({ binding: r.review_sha256, source, applied });
    } catch { setNotice("The exact saved versions are unavailable or changed. Reload the monitoring review."); }
    finally { setBusy(false); }
  }
  async function restore() {
    if (!r || !preview || preview.binding !== r.review_sha256 || !confirmed || busy) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ restored: boolean; workforce: Workforce }>("backend_workforce_restore_requested", {
        id: r.workforce_id, versionRevision: r.source_revision, expectedRevision: revision,
        proposalId, reviewSha256: r.review_sha256, confirmed: true,
      });
      if (!result?.restored || result.workforce?.id !== r.workforce_id || !hash(result.workforce.revision) ||
          result.workforce.revision === revision) throw new Error();
      setNotice("The original configuration was restored as a new revision. Refresh the Workforce dashboard.");
    } catch { setNotice("Restoration could not be confirmed. Refresh the monitoring review and check the current team before retrying."); }
    finally { setBusy(false); setPreview(undefined); setConfirmed(false); }
  }
  if (!r) return null;
  return <section aria-label="Requested rollback review">
    <h6>Review requested rollback</h6>
    <p>Owner request {r.decision_id} · {r.decision_reason.replaceAll("_", " ")}. Restoring affects the entire saved Workforce configuration.</p>
    <button type="button" disabled={busy} onClick={() => void inspect()}>Compare exact saved versions</button>
    {preview?.binding === r.review_sha256 && <>
      {([['Applied', preview.applied], ['Restore', preview.source]] as const).map(([label, version]) => <article className="candidate" key={label}>
        <h6>{label} · {version.name}</h6><code>{version.revision}</code>
        {version.tasks.map((task, index) => <div key={index}><strong>{task.role} · {task.model || "runtime default"}</strong>
          <p>Tools: {task.allowed_tools?.join(", ") || "none declared"} · connection: {task.connection_id || "none"}</p>
          <pre>{task.prompt}</pre></div>)}
        <p>Shared context</p><pre>{version.shared_context || "None"}</pre>
      </article>)}
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e => setConfirmed(e.target.checked)} />
        I reviewed both complete configurations and approve restoring the original.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void restore()}>Restore reviewed configuration</button>
      <button type="button" disabled={busy} onClick={() => { setPreview(undefined); setConfirmed(false); }}>Cancel</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
