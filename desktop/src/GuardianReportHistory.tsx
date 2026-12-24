import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { requireReportHistory, type ReportHistory, type ReportReceipt } from "./guardian-report-history";

export default function GuardianReportHistory({ assessment, disabled }: {
  assessment: SecurityAssessment; disabled: boolean;
}) {
  const [target, setTarget] = useState("");
  const [history, setHistory] = useState<ReportHistory | null>(null);
  const [baseline, setBaseline] = useState<number | null>(null);
  const [current, setCurrent] = useState<number | null>(null);
  const [cursor, setCursor] = useState<number | null>(null);
  const [trail, setTrail] = useState<(number | null)[]>([]);
  const [chosen, setChosen] = useState<ReportReceipt[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const identity = useRef({ id: assessment.id, updated: assessment.updated, disabled });
  identity.current = { id: assessment.id, updated: assessment.updated, disabled };
  useEffect(() => {
    ++generation.current;
    setTarget(""); setHistory(null); setBaseline(null); setCurrent(null);
    setCursor(null); setTrail([]); setChosen([]); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [assessment.id, assessment.updated]);

  function reset() {
    setHistory(null); setBaseline(null); setCurrent(null); setNotice("");
    setCursor(null); setTrail([]); setChosen([]);
  }
  async function review(compare: boolean, before = cursor, nextTrail = trail) {
    if (disabled || busy || !assessment.targets.includes(target) || (compare && (!history ||
        history.assessment_id !== assessment.id || history.updated !== assessment.updated ||
        !baseline || !current || baseline === current))) return;
    const ticket = ++generation.current;
    const active = () => ticket === generation.current && !identity.current.disabled &&
      identity.current.id === assessment.id && identity.current.updated === assessment.updated;
    setBusy(true); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", {
        action: "report_history", assessmentId: assessment.id, findingId: null,
        payload: { expected_updated: assessment.updated, target, baseline_id: compare ? baseline : null, current_id: compare ? current : null, before_id: before },
      });
      if (!active()) return;
      const result = requireReportHistory(raw, assessment.id, assessment.updated, target, compare ? baseline : null, compare ? current : null, before);
      if (compare && (JSON.stringify(result.receipts) !== JSON.stringify(history?.receipts) ||
          !result.comparison?.receipts.every(receipt => chosen.some(saved => JSON.stringify(saved) === JSON.stringify(receipt))))) {
        reset(); setNotice("Saved receipts changed. Load the history again."); return;
      }
      setCursor(before); setTrail(nextTrail);
      setHistory(result);
      setNotice(compare ? "Saved receipt comparison ready." : "Saved report receipts loaded.");
    } catch {
      if (active()) { reset(); setNotice("Saved report history could not be validated. Refresh the assessment and try again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  const options = [...new Map([...(history?.receipts ?? []), ...chosen].map(item => [item.event_id, item])).values()]
    .sort((a, b) => b.event_id - a.event_id);
  const first = options.find((item) => item.event_id === baseline);
  const candidates = options.filter((item) => !first || item.format === first.format);
  function rememberChoices(first: number | null, second: number | null) {
    setChosen(options.filter(item => item.event_id === first || item.event_id === second));
  }
  return <details className="candidate">
    <summary>Compare saved external report receipts</summary>
    <p>Compare the metadata of two saved imports for one exact target and format. Original reports are not retained or opened. Counts and digests cannot establish which findings changed or were fixed.</p>
    <fieldset disabled={disabled || busy}><legend>Saved report history</legend>
      <label>Exact saved target<select value={target} onChange={(event) => { setTarget(event.target.value); reset(); }}>
        <option value="">Choose a target</option>
        {assessment.targets.map((item) => <option key={item} value={item}>{item}</option>)}
      </select></label>
      <button type="button" disabled={!target} onClick={() => void review(false)}>Load saved report receipts</button>
      {history && history.assessment_id === assessment.id && history.updated === assessment.updated && <>
        <div><button type="button" disabled={!trail.length} onClick={() => void review(false, trail[trail.length - 1] ?? null, trail.slice(0, -1))}>Previous receipts</button>
          <span> Page {trail.length + 1} </span>
          <button type="button" disabled={history.next_before_id === null} onClick={() => void review(false, history.next_before_id, [...trail, cursor])}>Older receipts</button></div>
        {history.receipts.length === 0 && <p>No matching imports on this page.</p>}
        {!!options.length && <>
        <ul>{history.receipts.map((item) => <li key={item.event_id}>
          {item.format.toUpperCase()} · {new Date(item.created * 1000).toISOString()} · {item.results_seen} reported, {item.findings_imported} imported
          <br /><code>{item.sha256}</code> · unverified
        </li>)}</ul>
        <label>Baseline receipt<select value={baseline ?? ""} onChange={(event) => {
          setBaseline(event.target.value ? Number(event.target.value) : null); setCurrent(null);
          rememberChoices(event.target.value ? Number(event.target.value) : null, null);
          setHistory({ ...history, comparison: null }); setNotice("");
        }}><option value="">Choose baseline</option>
          {options.map((item) => <option key={item.event_id} value={item.event_id}>{item.format.toUpperCase()} · {item.sha256.slice(0, 12)} · #{item.event_id}</option>)}
        </select></label>
        <label>Comparison receipt<select value={current ?? ""} onChange={(event) => {
          setCurrent(event.target.value ? Number(event.target.value) : null);
          rememberChoices(baseline, event.target.value ? Number(event.target.value) : null);
          setHistory({ ...history, comparison: null }); setNotice("");
        }}><option value="">Choose comparison</option>
          {candidates.filter((item) => item.event_id !== baseline).map((item) => <option key={item.event_id} value={item.event_id}>{item.format.toUpperCase()} · {item.sha256.slice(0, 12)} · #{item.event_id}</option>)}
        </select></label>
        <button type="button" disabled={!baseline || !current || !first} onClick={() => void review(true)}>Compare saved receipts</button>
        {history.comparison && <p role="status">Reported result count difference {history.comparison.results_count_difference}; imported finding count difference {history.comparison.imported_count_difference}. {history.comparison.same_digest ? "Digests match." : "Digests differ."} No finding states changed.</p>}
      </>}</>}
    </fieldset>
    <p role="status">{notice}</p>
  </details>;
}
