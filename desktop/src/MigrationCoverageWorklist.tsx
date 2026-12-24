import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { MIGRATION_EXCLUSION_LABELS, parseMigrationCoverage, truncatedMigrationConversation } from "./migration-coverage";
import { migrationCoverageWorklist, verifyMigrationCoverageWorklist, type MigrationWorklistFilter } from "./migration-coverage-worklist";
import { saveReviewedJson } from "./save-reviewed-json";

export default function MigrationCoverageWorklist({ path, source, disabled, onOpenPage }: {
  path: string; source: string; disabled: boolean; onOpenPage: (offset: number, id?: string) => void;
}) {
  const [preview, setPreview] = useState<{ context: string; text: string }>();
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [filter, setFilter] = useState<MigrationWorklistFilter>("all");
  const [savedText, setSavedText] = useState("");
  const [restored, setRestored] = useState<ReturnType<typeof verifyMigrationCoverageWorklist>>();
  const [selectedRow, setSelectedRow] = useState<number>();
  const generation = useRef(0);
  const context = JSON.stringify([path, source, filter]);
  const live = useRef({ context, disabled });
  live.current = { context, disabled };
  useEffect(() => {
    generation.current++; setPreview(undefined); setConsent(false); setBusy(false); setNotice(""); setSavedText(""); setRestored(undefined); setSelectedRow(undefined);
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
  async function restore(index?: number) {
    if (disabled || busy || !savedText || (index !== undefined && !restored?.truncatedRows.includes(index))) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && live.current.context === context && !live.current.disabled;
    setBusy(true); setNotice("");
    try {
      const raw = await invoke<unknown>("backend_brain_conversation_coverage", { path, sourceSha256: source });
      const checked = verifyMigrationCoverageWorklist(savedText, parseMigrationCoverage(raw, source), source);
      if (!current()) return;
      if (index === undefined) { setRestored(checked); setSelectedRow(checked.truncatedRows[0]); setNotice("Saved worklist matches the current export. Nothing was imported."); return; }
      if (!checked.truncatedRows.includes(index)) throw new Error("Row changed");
      const offset = Math.floor(index / 200) * 200;
      const page = await invoke<unknown>("backend_brain_import_conversations", { path, offset });
      const id = truncatedMigrationConversation(page, source, offset, index);
      if (current()) { setNotice("Opening the verified conversation for review. Nothing was imported."); onOpenPage(offset, id); }
    } catch { if (current()) { setRestored(undefined); setNotice("The saved worklist could not be matched to the current export. Prepare a new worklist."); } }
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
    </fieldset>
    <fieldset disabled={disabled || busy}><legend>Reopen a saved worklist</legend>
      <p className="muted">Paste the saved worklist JSON to check it against this exact export. Only matching worklists can open conversations for review.</p>
      <label>Saved worklist JSON<textarea maxLength={1_000_000} value={savedText} onChange={event => { setSavedText(event.target.value); setRestored(undefined); setSelectedRow(undefined); setNotice(""); }} /></label>
      <button type="button" disabled={!savedText} onClick={() => void restore()}>Verify saved worklist</button>
      {restored && <><p>{restored.rowCount} matching rows · {restored.filter === "all" ? "All issues" : restored.filter === "truncated" ? "Truncated" : MIGRATION_EXCLUSION_LABELS[restored.filter]}</p>
        {!!restored.truncatedRows.length && <><label>Truncated source row<select value={selectedRow ?? ""} onChange={event => setSelectedRow(Number(event.target.value))}>
          {restored.truncatedRows.map(index => <option key={index} value={index}>Source row {index + 1}</option>)}
        </select></label><button type="button" disabled={selectedRow === undefined} onClick={() => void restore(selectedRow)}>Open selected conversation for review</button></>}</>}
      <button type="button" onClick={() => { setSavedText(""); setRestored(undefined); setSelectedRow(undefined); setNotice(""); }}>Clear saved worklist</button>
    </fieldset>{notice && <p role="status">{notice}</p>}
  </details>;
}
