import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseMigrationCoverage, type MigrationCoverage as Coverage } from "./migration-coverage";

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
      {result.pages.some((page) => page.rows > page.supported) && <details>
        <summary>Pages with skipped rows</summary>
        <ul>{result.pages.filter((page) => page.rows > page.supported).map((page) => <li key={page.offset}>
          Page {page.offset / 200 + 1} · {page.rows - page.supported} skipped · {page.supported} supported
          {page.supported > 0 && <button type="button" disabled={disabled || busy} onClick={() => onOpenPage(page.offset)}>Open page {page.offset / 200 + 1}</button>}
        </li>)}</ul>
      </details>}
    </>}
  </section>;
}
