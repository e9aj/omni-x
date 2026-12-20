import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { requireReportHistory, type ReportHistory } from "./guardian-report-history";

export default function GuardianReportHistory({ assessment, disabled }: {
  assessment: SecurityAssessment; disabled: boolean;
}) {
  const [target, setTarget] = useState("");
  const [history, setHistory] = useState<ReportHistory | null>(null);
  const [baseline, setBaseline] = useState<number | null>(null);
  const [current, setCurrent] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const alive = useRef(true);
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  function reset() {
    setHistory(null); setBaseline(null); setCurrent(null); setNotice("");
  }
  async function review(compare: boolean) {
    if (disabled || busy || !target || (compare && (!history || !baseline || !current || baseline === current))) return;
    setBusy(true); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", {
        action: "report_history", assessmentId: assessment.id, findingId: null,
        payload: { expected_updated: assessment.updated, target, baseline_id: compare ? baseline : null, current_id: compare ? current : null },
      });
      if (!alive.current || disabledRef.current) return;
      const result = requireReportHistory(raw, assessment.id, assessment.updated, target, compare ? baseline : null, compare ? current : null);
      if (compare && JSON.stringify(result.receipts) !== JSON.stringify(history?.receipts)) {
        reset(); setNotice("Saved receipts changed. Load the history again."); return;
      }
      setHistory(result);
      setNotice(compare ? "Saved receipt comparison ready." : "Saved report receipts loaded.");
    } catch {
      if (alive.current) { reset(); setNotice("Saved report history could not be validated. Refresh the assessment and try again."); }
    } finally { if (alive.current) setBusy(false); }
  }
  const first = history?.receipts.find((item) => item.event_id === baseline);
  const candidates = history?.receipts.filter((item) => !first || item.format === first.format) ?? [];
  return <details className="candidate">
    <summary>Compare saved external report receipts</summary>
    <p>Compare the metadata of two saved imports for one exact target and format. Original reports are not retained or opened. Counts and digests cannot establish which findings changed or were fixed.</p>
    <fieldset disabled={disabled || busy}><legend>Saved report history</legend>
      <label>Exact saved target<select value={target} onChange={(event) => { setTarget(event.target.value); reset(); }}>
        <option value="">Choose a target</option>
        {assessment.targets.map((item) => <option key={item} value={item}>{item}</option>)}
      </select></label>
      <button type="button" disabled={!target} onClick={() => void review(false)}>Load saved report receipts</button>
      {history && (history.receipts.length === 0 ? <p>No saved report imports for this target.</p> : <>
        <ul>{history.receipts.map((item) => <li key={item.event_id}>
          {item.format.toUpperCase()} · {new Date(item.created * 1000).toISOString()} · {item.results_seen} reported, {item.findings_imported} imported
          <br /><code>{item.sha256}</code> · unverified
        </li>)}</ul>
        <label>Baseline receipt<select value={baseline ?? ""} onChange={(event) => {
          setBaseline(event.target.value ? Number(event.target.value) : null); setCurrent(null);
          setHistory({ ...history, comparison: null }); setNotice("");
        }}><option value="">Choose baseline</option>
          {history.receipts.map((item) => <option key={item.event_id} value={item.event_id}>{item.format.toUpperCase()} · {item.sha256.slice(0, 12)} · #{item.event_id}</option>)}
        </select></label>
        <label>Comparison receipt<select value={current ?? ""} onChange={(event) => {
          setCurrent(event.target.value ? Number(event.target.value) : null); setHistory({ ...history, comparison: null }); setNotice("");
        }}><option value="">Choose comparison</option>
          {candidates.filter((item) => item.event_id !== baseline).map((item) => <option key={item.event_id} value={item.event_id}>{item.format.toUpperCase()} · {item.sha256.slice(0, 12)} · #{item.event_id}</option>)}
        </select></label>
        <button type="button" disabled={!baseline || !current || !first} onClick={() => void review(true)}>Compare saved receipts</button>
        {history.comparison && <p role="status">Reported result count difference {history.comparison.results_count_difference}; imported finding count difference {history.comparison.imported_count_difference}. {history.comparison.same_digest ? "Digests match." : "Digests differ."} No finding states changed.</p>}
      </>)}
    </fieldset>
    <p role="status">{notice}</p>
  </details>;
}
