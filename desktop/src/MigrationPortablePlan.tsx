import { useEffect, useRef, useState } from "react";
import { decodeMigrationPortablePlan, encodeMigrationPortablePlan, MIGRATION_PORTABLE_PLAN_MAX_BYTES } from "./migration-portable-plan";
import type { MigrationSelectionPlan } from "./migration-selection-plan";

export default function MigrationPortablePlan({ plan, disabled, onImport }: {
  plan: MigrationSelectionPlan | null; disabled: boolean; onImport: (plan: MigrationSelectionPlan) => boolean;
}) {
  const [exportPreview, setExportPreview] = useState<{ context: string; text: string } | null>(null);
  const [importPreview, setImportPreview] = useState<{ context: string; plan: MigrationSelectionPlan } | null>(null);
  const [exportConsent, setExportConsent] = useState(false);
  const [importConsent, setImportConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const context = JSON.stringify(plan);
  const latest = useRef({ context, disabled });
  latest.current = { context, disabled };
  const exportText = exportPreview?.context === context ? exportPreview.text : "";
  const imported = importPreview?.context === context ? importPreview.plan : null;
  useEffect(() => {
    generation.current++; setExportPreview(null); setImportPreview(null); setExportConsent(false); setImportConsent(false); setBusy(false);
    return () => { generation.current++; };
  }, [context]);

  async function prepareExport() {
    if (disabled || busy || !plan) return;
    const ticket = ++generation.current;
    setBusy(true); setExportPreview(null); setExportConsent(false); setNotice("");
    try {
      const text = await encodeMigrationPortablePlan(plan);
      if (ticket === generation.current && latest.current.context === context && !latest.current.disabled) setExportPreview({ context, text });
    } catch (error) { if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "Export unavailable."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function readFile(file: File | undefined) {
    const ticket = ++generation.current;
    setImportPreview(null); setImportConsent(false); setNotice(""); setBusy(false);
    if (!file || disabled) return;
    setBusy(true);
    try {
      if (!file.size || file.size > MIGRATION_PORTABLE_PLAN_MAX_BYTES) throw new Error("Selection plan file exceeds the size limit or is empty.");
      const next = await decodeMigrationPortablePlan(new Uint8Array(await file.arrayBuffer()));
      if (ticket === generation.current && !latest.current.disabled && latest.current.context === context) {
        setImportPreview({ context, plan: next }); setNotice("Integrity checked. Review the metadata before saving this plan locally.");
      }
    } catch (error) { if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "Selection plan could not be read."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  function download() {
    if (disabled || !exportText || !exportConsent || latest.current.context !== context) return;
    const url = URL.createObjectURL(new Blob([exportText], { type: "application/json;charset=utf-8" }));
    try {
      const link = document.createElement("a"); link.href = url; link.download = "omnix-migration-selection.json"; link.click();
      setNotice("Local download requested. Check your download location.");
    } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); setExportConsent(false); }
  }
  return <details className="candidate">
    <summary>Transfer a saved migration selection plan</summary>
    <p className="muted">The unencrypted JSON contains the export fingerprint, selected positions and destination folder. It excludes conversation text, titles and review marks. Its checksum detects corruption and cannot verify the sender.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Portable selection plan</legend>
      <button type="button" disabled={!plan} onClick={() => void prepareExport()}>Prepare saved plan for export</button>
      {exportText && <><label>Exact file contents<textarea className="document-preview" readOnly value={exportText} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={exportConsent} onChange={(event) => setExportConsent(event.target.checked)} /> I reviewed this unencrypted metadata.</label>
        <button type="button" disabled={!exportConsent} onClick={download}>Download reviewed plan</button>
        <button type="button" onClick={() => { setExportPreview(null); setExportConsent(false); }}>Discard export preview</button></>}
      <label>Choose a local selection plan JSON<input type="file" accept=".json,application/json" onChange={(event) => {
        const file = event.target.files?.[0]; event.target.value = ""; void readFile(file);
      }} /></label>
      {imported && <><label>Source fingerprint<input readOnly value={imported.source_sha256} /></label>
        <p>Destination folder {imported.folder} · export positions {imported.positions.map((position) => position + 1).join(", ")}</p>
        <label className="checkbox-row"><input type="checkbox" checked={importConsent} onChange={(event) => setImportConsent(event.target.checked)} /> I reviewed this metadata and authorise replacing any saved local selection plan.</label>
        <button type="button" disabled={!importConsent} onClick={() => {
          if (disabled || !importConsent || latest.current.context !== context) return;
          if (onImport(imported)) { setImportPreview(null); setImportConsent(false); setNotice("Plan saved locally. Inspect the exact export and review all notes again before importing."); }
          else setNotice("The local plan could not be replaced. Reload the saved plan before retrying.");
        }}>Save reviewed selection plan locally</button>
        <button type="button" onClick={() => { setImportPreview(null); setImportConsent(false); }}>Discard imported plan preview</button></>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
