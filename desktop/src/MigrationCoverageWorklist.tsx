import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { MIGRATION_EXCLUSION_LABELS, parseMigrationCoverage } from "./migration-coverage";
import { migrationCoverageWorklist, type MigrationWorklistFilter } from "./migration-coverage-worklist";
import { saveReviewedJson } from "./save-reviewed-json";

export default function MigrationCoverageWorklist({ path, source, disabled }: { path: string; source: string; disabled: boolean }) {
  const [preview, setPreview] = useState<{ context: string; text: string }>();
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [filter, setFilter] = useState<MigrationWorklistFilter>("all");
  const generation = useRef(0);
  const context = JSON.stringify([path, source, filter]);
  const live = useRef({ context, disabled });
  live.current = { context, disabled };
  useEffect(() => {
    generation.current++; setPreview(undefined); setConsent(false); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [context, disabled]);
  async function prepare(save: boolean) {
    if (disabled || busy || (save && (!consent || preview?.context !== context))) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && live.current.context === context && !live.current.disabled;
    setBusy(true); setConsent(false); setNotice("");
    try {
      const raw = await invoke<unknown>("backend_brain_conversation_coverage", { path, sourceSha256: source });
      const text = migrationCoverageWorklist(parseMigrationCoverage(raw, source), source, filter);
      if (!current()) return;
      if (!save) { setPreview({ context, text }); setNotice("Review the exact worklist before saving."); return; }
      if (text !== preview?.text) { setPreview(undefined); setNotice("Coverage changed. Prepare a new worklist."); return; }
      const saved = await saveReviewedJson("migration-coverage", text);
      if (current()) setNotice(saved ? "Reviewed worklist saved as a new local file." : "Save cancelled.");
    } catch { if (current()) setNotice(save ? "Save could not be confirmed. Check the destination before retrying." : "Coverage could not be verified."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate"><summary>Export skipped and truncated row worklist</summary>
    <p className="muted">The unencrypted worklist contains source positions, fixed issue categories and an export fingerprint. It excludes titles and conversation text.</p>
    <fieldset disabled={disabled || busy}><legend>Local coverage worklist</legend>
      <label>Include issue category<select value={filter} onChange={event => setFilter(event.target.value as MigrationWorklistFilter)}>
        <option value="all">All skipped and truncated rows</option>
        <option value="truncated">Truncated conversations</option>
        {Object.entries(MIGRATION_EXCLUSION_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <button type="button" onClick={() => void prepare(false)}>Prepare current worklist</button>
      {preview?.context === context && <><label>Exact worklist JSON<textarea className="document-preview" readOnly value={preview.text} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed this unencrypted metadata.</label>
        <button type="button" disabled={!consent} onClick={() => void prepare(true)}>Recheck and save new file</button>
        <button type="button" onClick={() => { setPreview(undefined); setConsent(false); }}>Discard worklist</button></>}
    </fieldset>{notice && <p role="status">{notice}</p>}
  </details>;
}
