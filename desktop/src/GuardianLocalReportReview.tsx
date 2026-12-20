import { useEffect, useRef, useState } from "react";
import { reviewLocalReport, type LocalReportFormat, type LocalReportRow } from "./guardian-local-report-review";

export default function GuardianLocalReportReview({ format, digest, count, getFile, disabled }: {
  format: LocalReportFormat; digest: string; count: number; getFile: () => File | undefined; disabled: boolean;
}) {
  const [rows, setRows] = useState<LocalReportRow[] | null>(null);
  const [page, setPage] = useState(0);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  useEffect(() => {
    generation.current++; setRows(null); setPage(0); setNotice(""); setBusy(false);
    return () => { generation.current++; };
  }, [digest, count, format]);
  async function load() {
    const file = getFile();
    if (!file || disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice(""); setRows(null); setPage(0);
    try {
      const result = await reviewLocalReport(file, format, digest, count);
      if (ticket !== generation.current || disabledRef.current || getFile() !== file) return;
      setRows(result); setNotice("Metadata matches the validated report digest. Claims remain unverified.");
    } catch {
      if (ticket === generation.current) setNotice("Report metadata could not be verified. Preview the file again.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate"><summary>Inspect reported rule and severity metadata</summary>
    <p>Review the metadata that will become local findings. Report messages, source and file paths are excluded. No scanner runs.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void load()}>Load verified report metadata</button>
    {rows && <>
      {rows.length === 0 ? <p>No findings in this report.</p> : <ul>{rows.slice(page * 20, (page + 1) * 20).map((row, index) =>
        <li key={page * 20 + index}><code>{row.rule}</code> · {row.severity}{row.line ? ` · reported line ${row.line}` : ""}</li>)}</ul>}
      {rows.length > 20 && <div><button type="button" disabled={disabled || page === 0} onClick={() => setPage(page - 1)}>Previous findings</button>
        <span> Page {page + 1} of {Math.ceil(rows.length / 20)} </span>
        <button type="button" disabled={disabled || (page + 1) * 20 >= rows.length} onClick={() => setPage(page + 1)}>Next findings</button></div>}
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
