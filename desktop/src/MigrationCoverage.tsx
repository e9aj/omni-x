import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { MIGRATION_EXCLUSION_LABELS, migrationCoverageReport, parseMigrationCoverage, truncatedMigrationConversation, type MigrationCoverage as Coverage, type MigrationExclusion } from "./migration-coverage";

const reasonKeys = Object.keys(MIGRATION_EXCLUSION_LABELS) as MigrationExclusion[];

export default function MigrationCoverage({ path, source, disabled, onOpenPage }: {
  path: string; source: string; disabled: boolean; onOpenPage: (offset: number, id?: string) => void;
}) {
  const [result, setResult] = useState<Coverage>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [pageOffset, setPageOffset] = useState(0);
  const [truncatedOffset, setTruncatedOffset] = useState(0);
  const [reason, setReason] = useState<MigrationExclusion | "all">("all");
  const [report, setReport] = useState<{ context: string; reason: MigrationExclusion | "all"; text: string }>();
  const context = JSON.stringify([path, source]);
  const latest = useRef({ context, disabled });
  latest.current = { context, disabled };
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current; setResult(undefined); setReport(undefined); setBusy(false); setNotice(""); setPageOffset(0); setTruncatedOffset(0); setReason("all");
    return () => { ++generation.current; };
  }, [context]);
  const current = result?.source_sha256 === source ? result : undefined;
  const skippedPages = current?.pages.filter((page) => page.skipped_rows.length) ?? [];
  const page = skippedPages.find((item) => item.offset === pageOffset) ?? skippedPages[0];
  const truncatedPages = current?.pages.filter(item => item.truncated_rows.length) ?? [];
  const truncatedPage = truncatedPages.find(item => item.offset === truncatedOffset) ?? truncatedPages[0];
  const preview = report?.context === context && report.reason === reason ? report : undefined;
  async function check() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    const isCurrent = () => ticket === generation.current && latest.current.context === context && !latest.current.disabled;
    setBusy(true); setResult(undefined); setReport(undefined); setNotice("Checking the exact local export…");
    try {
      const response = await invoke<unknown>("backend_brain_conversation_coverage", { path, sourceSha256: source });
      if (!isCurrent()) return;
      setResult(parseMigrationCoverage(response, source));
      setPageOffset(0); setReason("all");
      setNotice("Local coverage check finished. Nothing was imported.");
    } catch {
      if (isCurrent()) setNotice("Coverage could not be verified. Reinspect the exact export before retrying. Nothing was imported.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function download() {
    if (disabled || !preview || latest.current.context !== context) return;
    const url = URL.createObjectURL(new Blob([preview.text], { type: "application/json;charset=utf-8" }));
    try {
      const link = document.createElement("a");
      link.href = url; link.download = "omnix-migration-coverage.json"; link.click();
    } finally { window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
    setNotice("Coverage report download requested. No source content was included.");
  }
  async function openTruncated(offset: number, index: number) {
    if (disabled || busy || !current || !truncatedPage?.truncated_rows.includes(index) || truncatedPage.offset !== offset) return;
    const ticket = ++generation.current;
    const isCurrent = () => ticket === generation.current && latest.current.context === context && !latest.current.disabled;
    setBusy(true); setNotice("Rechecking the exact export page…");
    try {
      const raw = await invoke<unknown>("backend_brain_import_conversations", { path, offset });
      const id = truncatedMigrationConversation(raw, source, offset, index);
      if (isCurrent()) { setNotice("Opening the located conversation for local review. Nothing was imported."); onOpenPage(offset, id); }
    } catch { if (isCurrent()) setNotice("The located conversation could not be verified. Recheck export coverage first."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section className="candidate" aria-label="Conversation export coverage">
    <h4>Check export coverage</h4>
    <p className="muted">Count supported and skipped rows across this exact local export. Skipped rows may be unsupported, ambiguous or contain no supported visible text. The check creates no notes.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void check()}>{busy ? "Checking coverage…" : "Check local export coverage"}</button>
    {notice && <p role="status">{notice}</p>}
    {current && <>
      <p>{current.rows} source rows · {current.supported} supported · {current.skipped} skipped · {current.truncated} supported notes would be truncated</p>
      {!!current.truncated && <section aria-label="Locate truncated conversations">
        <h5>Locate conversations that would be truncated</h5>
        <p className="muted">Open a specific source row to review visible passages before choosing an import. Row numbers refer to the original export.</p>
        <label>Truncated conversation page<select value={truncatedPage?.offset ?? 0} disabled={disabled || busy} onChange={event => setTruncatedOffset(Number(event.target.value))}>
          {truncatedPages.map(item => <option key={item.offset} value={item.offset}>Page {item.offset / 200 + 1}</option>)}
        </select></label>
        <ul>{truncatedPage?.truncated_rows.map(index => <li key={index}>
          <button type="button" disabled={disabled || busy} onClick={() => void openTruncated(truncatedPage.offset, index)}>Open truncated source row {index + 1}</button>
        </li>)}</ul>
      </section>}
      {!!current.skipped && <>
        <h5>Why rows were skipped</h5>
        <p className="muted">These counts describe the local importer’s checks. Hidden and internal text remains excluded. No source text is shown here.</p>
        <ul>{reasonKeys.map((reason) => ({ reason, count: current.pages.reduce((sum, page) => sum + page.exclusions[reason], 0) }))
          .filter(({ count }) => count > 0).map(({ reason, count }) => <li key={reason}>{MIGRATION_EXCLUSION_LABELS[reason]} · {count}</li>)}</ul>
        <h5>Locate skipped source rows</h5>
        <p className="muted">Row numbers start at 1 in the export array. Numbered ZIP shards are joined in numeric order. Check the original export locally to investigate a skipped row. No hidden text is shown.</p>
        <label>Export page<select value={page?.offset ?? 0} onChange={(event) => setPageOffset(Number(event.target.value))}>
          {skippedPages.map((item) => <option key={item.offset} value={item.offset}>Page {item.offset / 200 + 1}</option>)}
        </select></label>
        <label>Skip reason<select value={reason} onChange={(event) => { setReason(event.target.value as MigrationExclusion | "all"); setReport(undefined); }}>
          <option value="all">All reasons</option>{reasonKeys.map((key) => <option key={key} value={key}>{MIGRATION_EXCLUSION_LABELS[key]}</option>)}
        </select></label>
        <ul>{page?.skipped_rows.filter((row) => reason === "all" || row.reason === reason).map((row) => <li key={row.index}>
          Source row {row.index + 1} · {MIGRATION_EXCLUSION_LABELS[row.reason]}</li>)}</ul>
        {page && !page.skipped_rows.some((row) => reason === "all" || row.reason === reason) && <p>No rows on this page match the selected reason.</p>}
        <button type="button" disabled={disabled} onClick={() => { setReport({ context, reason, text: migrationCoverageReport(current, reason) }); }}>
          Preview skipped-row report for this reason filter</button>
        {preview && <><label>Exact report for all pages<textarea className="document-preview" readOnly value={preview.text} /></label>
          <button type="button" disabled={disabled} onClick={download}>Download reviewed coverage report</button>
          <button type="button" onClick={() => setReport(undefined)}>Discard report preview</button></>}
      </>}
      {current.pages.some((page) => page.rows > page.supported) && <details>
        <summary>Pages with skipped rows</summary>
        <ul>{current.pages.filter((page) => page.rows > page.supported).map((page) => <li key={page.offset}>
          Page {page.offset / 200 + 1} · {page.rows - page.supported} skipped · {page.supported} supported
          <ul>{reasonKeys.filter((reason) => page.exclusions[reason] > 0).map((reason) => <li key={reason}>{MIGRATION_EXCLUSION_LABELS[reason]} · {page.exclusions[reason]}</li>)}</ul>
          {page.supported > 0 && <button type="button" disabled={disabled || busy} onClick={() => onOpenPage(page.offset)}>Open page {page.offset / 200 + 1}</button>}
        </li>)}</ul>
      </details>}
    </>}
  </section>;
}
