import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { MigrationBatchReceipt, MigrationBatchAudit } from "./migration-batch-audit";
import { auditRestoredMigrationBatch, decodeMigrationBatchReceipt, encodeMigrationBatchReceipt,
  MIGRATION_BATCH_RECEIPT_LIMIT, type MigrationBatchReceiptPlan } from "./migration-batch-receipt-plan";
import { prepareMigrationBatchRepair } from "./migration-batch-repair";
import { inspectReceiptDifference } from "./migration-receipt-difference";
import MigrationReceiptDifference from "./MigrationReceiptDifference";
import { rebindMigrationProvenance } from "./migration-provenance-recovery";
import { saveReviewedJson } from "./save-reviewed-json";

const LABELS: Record<MigrationBatchAudit["state"], string> = {
  exact: "Exact reviewed text", different: "Saved note differs", missing: "Saved note missing",
  source_unverified: "Original source could not be verified", note_unavailable: "Saved note could not be checked",
};

export default function MigrationBatchReceiptReview({ sourcePath, sourceHash, receipts, disabled, onOpenSource }: {
  sourcePath: string; sourceHash: string; receipts?: MigrationBatchReceipt[]; disabled: boolean;
  onOpenSource: (offset: number, id: string) => void;
}) {
  const context = JSON.stringify([sourcePath, sourceHash, receipts]);
  const live = useRef({ context, disabled });
  live.current = { context, disabled };
  const generation = useRef(0);
  const [exportText, setExportText] = useState("");
  const [consent, setConsent] = useState(false);
  const [plan, setPlan] = useState<MigrationBatchReceiptPlan>();
  const [results, setResults] = useState<MigrationBatchAudit[]>();
  const [difference, setDifference] = useState<{ expected: string; existing: string; path: string }>();
  const [originalPath, setOriginalPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    generation.current++; setExportText(""); setConsent(false); setPlan(undefined); setResults(undefined); setDifference(undefined); setOriginalPath(""); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [context]);
  const current = (ticket: number) => ticket === generation.current && live.current.context === context && !live.current.disabled;
  async function inspectReceiptSource(path: string, conversationId: string, sourceSha256: string) {
    const result = await invoke<Record<string, unknown>>("backend_brain_inspect_conversation", { path, conversationId, sourceSha256 });
    if (!originalPath) return result;
    if (typeof result.content !== "string") throw new Error("Invalid source note.");
    return { ...result, content: rebindMigrationProvenance(result.content, path, originalPath, sourceSha256) };
  }

  async function prepare() {
    if (disabled || busy || !receipts?.length) return;
    const ticket = ++generation.current;
    setBusy(true); setExportText(""); setConsent(false); setNotice("");
    try {
      const text = await encodeMigrationBatchReceipt(sourceHash, receipts);
      if (current(ticket)) setExportText(text);
    } catch { if (current(ticket)) setNotice("The batch receipt could not be prepared."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function save() {
    if (disabled || busy || saving || !consent || !exportText || live.current.context !== context) return;
    const ticket = ++generation.current;
    setSaving(true); setConsent(false); setNotice("");
    try {
      const saved = await saveReviewedJson("migration-batch-receipt", exportText);
      if (current(ticket)) setNotice(saved ? "Reviewed receipt saved as a new local file." : "Receipt save cancelled.");
    } catch {
      if (current(ticket)) setNotice("Receipt save could not be confirmed. Check the selected location before retrying.");
    } finally { setSaving(false); }
  }
  async function open(file?: File) {
    if (disabled || busy || !file) return;
    const ticket = ++generation.current;
    setBusy(true); setPlan(undefined); setResults(undefined); setDifference(undefined); setOriginalPath(""); setNotice("");
    try {
      if (!file.size || file.size > MIGRATION_BATCH_RECEIPT_LIMIT) throw new Error();
      const decoded = await decodeMigrationBatchReceipt(new Uint8Array(await file.arrayBuffer()));
      if (!current(ticket)) return;
      if (decoded.source_sha256 !== sourceHash) throw new Error();
      setPlan(decoded); setNotice("Receipt metadata loaded. Review the destinations before checking.");
    } catch { if (current(ticket)) setNotice("The receipt is invalid or belongs to a different export. Inspect the exact original export first."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function verify() {
    if (disabled || busy || !plan || plan.source_sha256 !== sourceHash) return;
    const ticket = ++generation.current;
    setBusy(true); setResults(undefined); setDifference(undefined); setNotice("Checking the exact source and saved notes locally…");
    try {
      const result = await auditRestoredMigrationBatch(plan, sourcePath, sourceHash,
        offset => invoke("backend_brain_import_conversations", { path: sourcePath, offset }),
        inspectReceiptSource,
        path => invoke("backend_brain_note", { path }), () => current(ticket));
      if (current(ticket)) { setResults(result); setNotice("Read-only receipt check finished. No notes or recovery locks changed."); }
    } catch { if (current(ticket)) setNotice("The receipt could not be verified. Reinspect the original export and retry."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function reopenMissing(path: string) {
    if (disabled || busy || !plan || !results?.some(item => item.path === path && item.state === "missing")) return;
    const entry = plan.entries.find(item => item.path === path);
    if (!entry) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("Rechecking the exact source and missing destination…");
    try {
      const target = await prepareMigrationBatchRepair(plan, entry.position, sourcePath, sourceHash,
        offset => invoke("backend_brain_import_conversations", { path: sourcePath, offset }),
        inspectReceiptSource,
        path => invoke("backend_brain_note", { path }), () => current(ticket));
      if (!current(ticket)) return;
      setNotice(`Source row opened for fresh full-note review. Enter ${target.path} as the destination if still appropriate. No note was created and no recovery lock was released.`);
      onOpenSource(target.offset, target.conversationId);
    } catch {
      if (current(ticket)) { setResults(undefined); setNotice("The source or destination changed or could not be checked. Verify the receipt again. Nothing was changed."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  async function compareDifferent(path: string) {
    if (disabled || busy || !plan || !results?.some(item => item.path === path && item.state === "different")) return;
    const entry = plan.entries.find(item => item.path === path);
    if (!entry) return;
    const ticket = ++generation.current;
    setBusy(true); setDifference(undefined); setNotice("Rechecking both notes locally…");
    try {
      const result = await inspectReceiptDifference(plan, entry.position, sourcePath, sourceHash,
        offset => invoke("backend_brain_import_conversations", { path: sourcePath, offset }),
        inspectReceiptSource,
        path => invoke("backend_brain_note", { path }), () => current(ticket));
      if (current(ticket)) { setDifference({ ...result, path }); setNotice("Both notes rechecked for local comparison."); }
    } catch {
      if (current(ticket)) { setResults(undefined); setNotice("The source or saved note changed. Verify the receipt again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Save or reopen batch verification receipts</summary>
    <p className="muted">Receipts contain source and note fingerprints, export positions and Brain destination paths. They exclude conversation text, titles, IDs and source paths. Paths and fingerprints may reveal private information. Checksums detect changes and do not authenticate the sender.</p>
    <fieldset disabled={disabled || busy || saving}><legend>Portable batch receipt</legend>
      {!!receipts?.length && <>
        <button type="button" onClick={() => void prepare()}>Prepare current batch receipt</button>
        {exportText && <>
          <label>Exact receipt JSON<textarea className="document-preview" readOnly value={exportText} /></label>
          <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed the paths and fingerprints.</label>
          <button type="button" disabled={!consent} onClick={() => void save()}>Save reviewed receipt</button>
          <button type="button" onClick={() => { setExportText(""); setConsent(false); }}>Discard receipt preview</button>
        </>}
      </>}
      <label>Choose a local batch receipt<input type="file" accept=".json,application/json" onChange={event => {
        const file = event.target.files?.[0]; event.target.value = ""; void open(file);
      }} /></label>
      {plan && <>
        <p>Exact source fingerprint <code>{plan.source_sha256}</code></p>
        <label>Original export path used when importing (optional, if the export moved)
          <input value={originalPath} maxLength={400} onChange={event => {
            setOriginalPath(event.target.value); setResults(undefined); setDifference(undefined);
          }} />
        </label>
        <p className="muted">The selected export must still match the receipt. The original path is used only to reconstruct the recorded provenance for fingerprint comparison.</p>
        <ul>{plan.entries.map(entry => <li key={entry.position}>Export row {entry.position + 1} → {entry.path} · {entry.message_count} messages{entry.import_truncated ? " · truncated" : ""} · <code>{entry.content_sha256}</code></li>)}</ul>
        <button type="button" onClick={() => void verify()}>Verify reviewed receipt against Brain</button>
        <button type="button" onClick={() => { setPlan(undefined); setResults(undefined); setDifference(undefined); setOriginalPath(""); }}>Discard loaded receipt</button>
      </>}
      {results && <ul>{results.map(result => <li key={result.path}>{result.path} · {LABELS[result.state]}
        {result.state === "missing" && <button type="button" disabled={disabled || busy} onClick={() => void reopenMissing(result.path)}>Recheck and open source for new review</button>}
        {result.state === "different" && <button type="button" disabled={disabled || busy} onClick={() => void compareDifferent(result.path)}>Recheck and compare locally</button>}
      </li>)}</ul>}
      {difference && <><h4>Comparison · {difference.path}</h4>
        <MigrationReceiptDifference key={difference.path} expected={difference.expected} existing={difference.existing} />
        <button type="button" onClick={() => setDifference(undefined)}>Close comparison</button></>}
      {results?.some(result => result.state === "missing") && <p className="muted">A missing note can be reviewed again in the normal import form. Existing recovery locks remain in force. Nothing is retried automatically.</p>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
