import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { requireBanditComparison, requireBanditPreview, type BanditComparison, type BanditPreview } from "./security-bandit-preview";
import GuardianLocalReportReview from "./GuardianLocalReportReview";

async function encodeReport(file: File | undefined): Promise<string> {
  if (!file || file.size < 1 || file.size > 600_000) throw new Error("Choose a Bandit JSON report no larger than 600 KB.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (bytes.length !== file.size) throw new Error("The selected report changed while reading.");
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 0x8000) binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  return btoa(binary);
}

export function GuardianBanditImport({ assessment, connected, onImported }: {
  assessment: SecurityAssessment; connected: boolean; onImported: () => Promise<void>;
}) {
  const file = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState("");
  const [preview, setPreview] = useState<BanditPreview | null>(null);
  const [comparison, setComparison] = useState<BanditComparison | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const authorised = connected && ["authorised", "active"].includes(assessment.state) &&
    Boolean(assessment.authorization_expires && assessment.authorization_expires > Date.now() / 1000);
  async function review() {
    if (!authorised || !target || busy) return;
    setBusy(true); setPreview(null); setComparison(null); setNotice("");
    try {
      const encoded = await encodeReport(file.current?.files?.[0]);
      const response = await invoke("backend_security_workspace", { action: "bandit_preview", assessmentId: assessment.id,
        findingId: null, payload: { target, bandit_base64: encoded } });
      setPreview(requireBanditPreview(response, target));
    } catch (error) { setNotice(`Preview unavailable: ${String(error)}`); }
    finally { setBusy(false); }
  }
  async function compare() {
    if (!authorised || !preview || preview.target !== target || busy) return;
    setBusy(true); setComparison(null); setNotice("");
    try {
      const encoded = await encodeReport(file.current?.files?.[0]);
      const response = await invoke("backend_security_workspace", { action: "bandit_compare", assessmentId: assessment.id,
        findingId: null, payload: { target, bandit_base64: encoded } });
      setComparison(requireBanditComparison(response, preview));
    } catch (error) { setNotice(`Comparison unavailable: ${String(error)}`); setPreview(null); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!authorised || !preview || preview.target !== target || preview.import_status !== "available" || busy) return;
    setBusy(true); setNotice("");
    try {
      const encoded = await encodeReport(file.current?.files?.[0]);
      const fresh = requireBanditPreview(await invoke("backend_security_workspace", { action: "bandit_preview",
        assessmentId: assessment.id, findingId: null, payload: { target, bandit_base64: encoded } }), target);
      if (fresh.import_status !== "available" || fresh.sha256 !== preview.sha256 ||
          fresh.results_seen !== preview.results_seen || fresh.findings_imported !== preview.findings_imported) {
        setNotice("The report or saved import history changed. Preview it again before importing."); return;
      }
      const result = await invoke<{ sha256: string; results_seen: number; findings_imported: number; provenance: string }>("backend_security_workspace", {
        action: "bandit_import", assessmentId: assessment.id, findingId: null,
        payload: { target, bandit_base64: encoded, expected_sha256: preview.sha256 },
      });
      if (result.sha256 !== preview.sha256 || result.results_seen !== preview.results_seen ||
          result.findings_imported !== preview.findings_imported || result.provenance !== "unverified_external_report_no_scanner_execution") {
        throw new Error("Import confirmation differed. Refresh the assessment before retrying.");
      }
      setNotice(`Imported ${result.findings_imported} unverified Bandit finding(s).`);
      await onImported();
    } catch (error) { setNotice(`Import was not confirmed. Refresh the assessment before retrying: ${String(error)}`); }
    finally { setPreview(null); setComparison(null); setBusy(false); }
  }
  return <section className="candidate" aria-label="Import Bandit JSON report"><h4>Import Bandit JSON</h4>
    <p className="muted">Select a local report and its exact authorised target. Up to 600 KB and 200 results. Source, paths and report messages are discarded. No scanner runs and no target is contacted.</p>
    <label>Exact target<select value={target} disabled={busy} onChange={(event) => { setTarget(event.target.value); setPreview(null); setComparison(null); }}>
      <option value="">Choose allowlisted target</option>{assessment.targets.map((item) => <option key={item} value={item}>{item}</option>)}
    </select></label>
    <label>Bandit JSON file<input ref={file} type="file" accept=".json,application/json" disabled={busy} onChange={() => { setPreview(null); setComparison(null); }} /></label>
    <button type="button" disabled={!authorised || busy || !target} onClick={() => void review()}>Preview Bandit report</button>
    {preview && <section aria-label="Bandit report preview"><p>{preview.target} · {preview.results_seen} result(s) · {preview.findings_imported} new finding(s)</p>
      <p>SHA-256 <code>{preview.sha256}</code></p><p>Reported claims remain unverified. Import creates open findings only.</p>
      <GuardianLocalReportReview format="bandit" digest={preview.sha256} count={preview.findings_imported}
        getFile={() => file.current?.files?.[0]} disabled={!authorised || busy} />
      {preview.import_status === "already_imported" && <p role="status">This exact report was already imported into this assessment. Import is unavailable.</p>}
      <button type="button" disabled={!authorised || busy} onClick={() => void compare()}>Compare with last saved Bandit import</button>
      <button type="button" disabled={!authorised || busy || preview.import_status !== "available"} onClick={() => void save()}>Import this reviewed Bandit report</button>
    </section>}
    {comparison && <section aria-label="Saved Bandit comparison"><h5>Read-only comparison</h5>
      <p>{comparison.status === "unchanged" ? "Exact report unchanged" : "Report changed; owner review required"}.</p>
      <p>Saved: {comparison.baseline_results_seen} result(s) · <code>{comparison.baseline_sha256}</code></p>
      <p>Selected: {comparison.current_results_seen} result(s) · <code>{comparison.current_sha256}</code></p>
      <p>No findings were changed. A changed report does not establish a fix.</p>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
