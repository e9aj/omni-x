import { useEffect, useRef, useState } from "react";
import type { LocalDiagnostics } from "./diagnostics-comparison";
import { buildDiagnosticsExport, DIAGNOSTIC_EXPORT_FIELDS, DIAGNOSTIC_FIELD_LABELS, type DiagnosticExportField } from "./diagnostics-export";

export default function DiagnosticsExportReview({ snapshot }: { snapshot: LocalDiagnostics }) {
  const [fields, setFields] = useState<DiagnosticExportField[]>(["version", "database_check"]);
  const [preview, setPreview] = useState<{ snapshot: LocalDiagnostics; json: string }>();
  const [notice, setNotice] = useState("");
  const current = useRef(snapshot);
  current.current = snapshot;
  useEffect(() => { setPreview(undefined); setNotice(""); }, [snapshot]);
  const visible = preview?.snapshot === snapshot ? preview : undefined;

  function prepare() {
    try { setPreview({ snapshot, json: buildDiagnosticsExport(snapshot, fields) }); setNotice("Review the exact JSON before downloading."); }
    catch (error) { setPreview(undefined); setNotice(error instanceof Error ? error.message : "The export could not be prepared."); }
  }
  function download() {
    if (!visible || current.current !== visible.snapshot) return;
    try {
      if (buildDiagnosticsExport(current.current, fields) !== visible.json) throw new Error("stale");
      const url = URL.createObjectURL(new Blob([visible.json], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url; link.download = "omnix-diagnostics.json"; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setNotice("The reviewed JSON was offered for local download."); setPreview(undefined);
    } catch { setPreview(undefined); setNotice("The snapshot changed or the download could not be prepared. Review it again."); }
  }
  return <section className="candidate" aria-label="Review diagnostic export">
    <h4>Review diagnostic export</h4>
    <p className="muted">Choose which local fields to include. Activity counts and capture time can reveal recent use. Nothing is sent to a service.</p>
    <fieldset><legend>Export fields</legend>
      {DIAGNOSTIC_EXPORT_FIELDS.map((field) => <label key={field}><input type="checkbox" checked={fields.includes(field)} onChange={(event) => {
        setFields((items) => event.target.checked ? [...items, field] : items.filter((item) => item !== field));
        setPreview(undefined); setNotice("");
      }} /> {DIAGNOSTIC_FIELD_LABELS[field]}</label>)}
    </fieldset>
    <button type="button" disabled={!fields.length} onClick={prepare}>Preview sanitised JSON</button>
    {visible && <>
      <pre aria-label="Exact diagnostic JSON for download">{visible.json}</pre>
      <button type="button" onClick={download}>Download reviewed JSON</button>
      <button type="button" onClick={() => { setPreview(undefined); setNotice("Export preview discarded."); }}>Discard export preview</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
