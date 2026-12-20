import { useEffect, useRef, useState } from "react";
import type { LocalDiagnostics } from "./diagnostics-comparison";
import { buildDiagnosticsExport, DIAGNOSTIC_EXPORT_FIELDS, DIAGNOSTIC_FIELD_LABELS, type DiagnosticExportField } from "./diagnostics-export";
import { saveReviewedJson } from "./save-reviewed-json";

export default function DiagnosticsExportReview({ snapshot }: { snapshot: LocalDiagnostics }) {
  const [fields, setFields] = useState<DiagnosticExportField[]>(["version", "database_check"]);
  const [preview, setPreview] = useState<{ snapshot: LocalDiagnostics; json: string }>();
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const current = useRef(snapshot);
  current.current = snapshot;
  useEffect(() => { setPreview(undefined); setNotice(""); }, [snapshot]);
  const visible = preview?.snapshot === snapshot ? preview : undefined;

  function prepare() {
    try { setPreview({ snapshot, json: buildDiagnosticsExport(snapshot, fields) }); setNotice("Review the exact JSON before saving."); }
    catch (error) { setPreview(undefined); setNotice(error instanceof Error ? error.message : "The export could not be prepared."); }
  }
  async function save() {
    if (!visible || current.current !== visible.snapshot || saving) return;
    setSaving(true); setNotice("");
    try {
      if (buildDiagnosticsExport(current.current, fields) !== visible.json) throw new Error("stale");
      const saved = await saveReviewedJson("diagnostics", visible.json);
      if (current.current !== visible.snapshot) return;
      setNotice(saved ? "Reviewed JSON saved to the selected new local file." : "Save cancelled. No file was created.");
    } catch {
      if (current.current === visible.snapshot) setNotice("The diagnostic save could not be confirmed. Check the selected location before reviewing again.");
    } finally {
      if (current.current === visible.snapshot) setPreview(undefined);
      setSaving(false);
    }
  }
  return <section className="candidate" aria-label="Review diagnostic export">
    <h4>Review diagnostic export</h4>
    <p className="muted">Choose which local fields to include. Activity counts and capture time can reveal recent use. Nothing is sent to a service.</p>
    <fieldset disabled={saving}><legend>Export fields</legend>
      {DIAGNOSTIC_EXPORT_FIELDS.map((field) => <label key={field}><input type="checkbox" checked={fields.includes(field)} onChange={(event) => {
        setFields((items) => event.target.checked ? [...items, field] : items.filter((item) => item !== field));
        setPreview(undefined); setNotice("");
      }} /> {DIAGNOSTIC_FIELD_LABELS[field]}</label>)}
    </fieldset>
    <button type="button" disabled={!fields.length || saving} onClick={prepare}>Preview sanitised JSON</button>
    {visible && <>
      <pre aria-label="Exact diagnostic JSON for saving">{visible.json}</pre>
      <button type="button" disabled={saving} onClick={() => void save()}>{saving ? "Saving reviewed JSON…" : "Save reviewed JSON"}</button>
      <button type="button" disabled={saving} onClick={() => { setPreview(undefined); setNotice("Export preview discarded."); }}>Discard export preview</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
