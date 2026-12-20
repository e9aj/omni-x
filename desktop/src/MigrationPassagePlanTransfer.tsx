import { useEffect, useRef, useState } from "react";
import { saveReviewedJson } from "./save-reviewed-json";
import { decodeMigrationPassagePlan, encodeMigrationPassagePlan, MIGRATION_PASSAGE_PLAN_LIMIT, restoreMigrationPassagePlan } from "./migration-passage-plan";
import type { MultiWindowDraft } from "./migration-multi-window";
import type { MigrationMessageWindow } from "./migration-message-window";

export default function MigrationPassagePlanTransfer({ path, id, sha, draft, reviewed, disabled, readPage, onRestore, singlePageOnly = false, multiPageOnly = false }: {
  path: string; id: string; sha: string; draft: MultiWindowDraft | undefined; reviewed: boolean; disabled: boolean;
  readPage: (offset: number) => Promise<MigrationMessageWindow>; onRestore: (draft: MultiWindowDraft) => void; singlePageOnly?: boolean; multiPageOnly?: boolean;
}) {
  const [exportPreview, setExportPreview] = useState<{ draft: MultiWindowDraft; text: string }>();
  const [consent, setConsent] = useState(false);
  const [restorePreview, setRestorePreview] = useState<{ context: string; draft: MultiWindowDraft }>();
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const context = JSON.stringify([path, id, sha]);
  const latest = useRef({ context, draft, reviewed, disabled });
  latest.current = { context, draft, reviewed, disabled };
  useEffect(() => {
    generation.current++; setExportPreview(undefined); setConsent(false); setRestorePreview(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [context]);
  useEffect(() => { setExportPreview(undefined); setConsent(false); }, [draft, reviewed]);
  const exportText = reviewed && exportPreview && exportPreview.draft === draft ? exportPreview.text : "";
  const restored = restorePreview?.context === context ? restorePreview.draft : undefined;

  async function prepare() {
    if (!draft || !reviewed || disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setExportPreview(undefined); setConsent(false); setNotice("");
    try {
      const text = await encodeMigrationPassagePlan(draft);
      if (ticket === generation.current && latest.current.context === context && latest.current.draft === draft &&
          latest.current.reviewed && !latest.current.disabled) setExportPreview({ draft, text });
    } catch { if (ticket === generation.current) setNotice("The passage plan could not be prepared."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function save() {
    if (disabled || busy || saving || !reviewed || !draft || !exportText || !consent ||
        latest.current.context !== context || latest.current.draft !== draft) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.context === context &&
      latest.current.draft === draft && latest.current.reviewed && !latest.current.disabled;
    setSaving(true); setConsent(false); setNotice("");
    try {
      const saved = await saveReviewedJson("migration-passage-plan", exportText);
      if (current()) setNotice(saved ? "Reviewed passage plan saved as a new local file." : "Passage plan save cancelled.");
    } catch {
      if (current()) setNotice("Passage plan save could not be confirmed. Check the selected location before retrying.");
    } finally { setSaving(false); }
  }
  async function importFile(file?: File) {
    if (disabled || busy || !file) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.context === context && !latest.current.disabled;
    setRestorePreview(undefined); setNotice(""); setBusy(true);
    try {
      if (!file.size || file.size > MIGRATION_PASSAGE_PLAN_LIMIT) throw new Error("Choose a passage plan of 4 KB or less.");
      const plan = await decodeMigrationPassagePlan(new Uint8Array(await file.arrayBuffer()));
      if (singlePageOnly && plan.pages.length !== 1) {
        if (current()) setNotice("Open cross-page selection to recover this multi-page plan.");
        return;
      }
      if (multiPageOnly && plan.pages.length === 1) {
        if (current()) setNotice("Open the message browser to recover this single-page plan.");
        return;
      }
      const result = await restoreMigrationPassagePlan(plan, id, sha, readPage, current);
      if (current()) { setRestorePreview({ context, draft: result }); setNotice("Source and draft fingerprints matched. Review the exact reconstructed text."); }
    } catch {
      if (current()) setNotice("The passage plan could not be verified against the exact original export and conversation.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Export or recover a passage plan</summary>
    <p className="muted">The unencrypted plan contains export and draft fingerprints, conversation position and selected ranges. It excludes text, titles, paths and conversation IDs. Fingerprints can link identical material. Recovery requires the exact original export and a new text review. Checksums do not authenticate the sender.</p>
    <fieldset disabled={disabled || busy || saving}><legend>Local passage plan</legend>
      <button type="button" disabled={!draft || !reviewed} onClick={() => void prepare()}>Prepare reviewed passage plan</button>
      {exportText && <><label>Exact plan JSON<textarea className="document-preview" readOnly value={exportText} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed this unencrypted metadata.</label>
        <button type="button" disabled={!consent} onClick={() => void save()}>Save reviewed passage plan</button>
        <button type="button" onClick={() => { setExportPreview(undefined); setConsent(false); }}>Discard export preview</button></>}
      <label>Choose a local passage plan<input type="file" accept=".json,application/json" onChange={event => {
        const file = event.target.files?.[0]; event.target.value = ""; void importFile(file);
      }} /></label>
      {restored && <><label>Exact reconstructed draft<textarea className="document-preview" readOnly value={restored.note} /></label>
        <button type="button" onClick={() => {
          if (disabled || latest.current.context !== context) return;
          onRestore(restored); setRestorePreview(undefined); setNotice("Recovered selection replaced the current local selection. Review it again before opening Studio.");
        }}>Replace local selection with reconstructed text</button>
        <button type="button" onClick={() => setRestorePreview(undefined)}>Discard recovered selection</button></>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
