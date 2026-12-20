import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { trialComparisonRows, type TrialComparison } from "./workforce-trial-comparison";

export function WorkforceTrialComparison({ proposalId, trialId }: { proposalId: string; trialId: string }) {
  const [comparison, setComparison] = useState<TrialComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function load() {
    if (busy) return;
    setBusy(true); setComparison(undefined); setNotice("");
    try {
      const result = await invoke<TrialComparison>("backend_workforce_trial", { id: proposalId, body: { action: "comparison" } });
      trialComparisonRows(result, proposalId, trialId);
      setComparison(result);
    } catch { setNotice("The current rated evidence could not be verified. Refresh the trial before comparing."); }
    finally { setBusy(false); }
  }
  return <section aria-label="Controlled trial evidence comparison">
    <button type="button" disabled={busy} onClick={() => void load()}>Compare recorded quality, time and tokens</button>
    {comparison && <>
      <table><thead><tr><th>Measure</th><th>Source</th><th>Proposed</th><th>Proposed − source</th></tr></thead>
        <tbody>{trialComparisonRows(comparison, proposalId, trialId).map(row => <tr key={row.field}>
          <th>{row.label}<br /><small>{row.direction}</small></th><td>{row.source}</td><td>{row.proposed}</td><td>{row.delta}</td>
        </tr>)}</tbody></table>
      <p className="muted">One controlled test case and your recorded ratings. Elapsed time is measured for each job;
        token counts come from provider usage reports. These observations do not establish general improvement.
        Approval and application remain separate.</p>
      <p>Evidence <code>{comparison.comparison_sha256}</code></p>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
