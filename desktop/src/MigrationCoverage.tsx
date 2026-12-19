import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { MIGRATION_EXCLUSION_LABELS, parseMigrationCoverage, type MigrationCoverage as Coverage, type MigrationExclusion } from "./migration-coverage";

const reasonKeys = Object.keys(MIGRATION_EXCLUSION_LABELS) as MigrationExclusion[];

export default function MigrationCoverage({ path, source, disabled, onOpenPage }: {
  path: string; source: string; disabled: boolean; onOpenPage: (offset: number) => void;
}) {
  const [result, setResult] = useState<Coverage>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function check() {
    if (disabled || busy) return;
    setBusy(true); setResult(undefined); setNotice("Checking the exact local export…");
    try {
      const response = await invoke<unknown>("backend_brain_conversation_coverage", { path, sourceSha256: source });
      setResult(parseMigrationCoverage(response, source));
      setNotice("Local coverage check finished. Nothing was imported.");
    } catch {
      setNotice("Coverage could not be verified. Reinspect the exact export before retrying. Nothing was imported.");
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Conversation export coverage">
    <h4>Check export coverage</h4>
    <p className="muted">Count supported and skipped rows across this exact local export. Skipped rows may be unsupported, ambiguous or contain no supported visible text. The check creates no notes.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void check()}>{busy ? "Checking coverage…" : "Check local export coverage"}</button>
    {notice && <p role="status">{notice}</p>}
    {result && <>
      <p>{result.rows} source rows · {result.supported} supported · {result.skipped} skipped · {result.truncated} supported notes would be truncated</p>
      {!!result.skipped && <>
        <h5>Why rows were skipped</h5>
        <p className="muted">These counts describe the local importer’s checks. Hidden and internal text remains excluded. No source text is shown here.</p>
        <ul>{reasonKeys.map((reason) => ({ reason, count: result.pages.reduce((sum, page) => sum + page.exclusions[reason], 0) }))
          .filter(({ count }) => count > 0).map(({ reason, count }) => <li key={reason}>{MIGRATION_EXCLUSION_LABELS[reason]} · {count}</li>)}</ul>
      </>}
      {result.pages.some((page) => page.rows > page.supported) && <details>
        <summary>Pages with skipped rows</summary>
        <ul>{result.pages.filter((page) => page.rows > page.supported).map((page) => <li key={page.offset}>
          Page {page.offset / 200 + 1} · {page.rows - page.supported} skipped · {page.supported} supported
          <ul>{reasonKeys.filter((reason) => page.exclusions[reason] > 0).map((reason) => <li key={reason}>{MIGRATION_EXCLUSION_LABELS[reason]} · {page.exclusions[reason]}</li>)}</ul>
          {page.supported > 0 && <button type="button" disabled={disabled || busy} onClick={() => onOpenPage(page.offset)}>Open page {page.offset / 200 + 1}</button>}
        </li>)}</ul>
      </details>}
    </>}
  </section>;
}
