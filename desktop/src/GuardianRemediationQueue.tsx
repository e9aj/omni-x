import { useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { SECURITY_NEXT_ACTIONS } from "./security-types";
import { guardianRemediationQueue, verifyRemediationQueueEntry, type RemediationQueueEntry } from "./guardian-remediation-queue";

const PAGE = 20;
export default function GuardianRemediationQueue({ assessments, selectedId, disabled, onSelect, onFocus }: {
  assessments: SecurityAssessment[]; selectedId: string; disabled: boolean;
  onSelect: (id: string) => void; onFocus: (id: string) => void;
}) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [expanded, setExpanded] = useState(false);
  const [filter, setFilter] = useState<"due" | "all" | "high">("due");
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState<RemediationQueueEntry | null>(null);
  const live = useRef({ selectedId, disabled, assessments });
  live.current = { selectedId, disabled, assessments };
  const queue = useMemo(() => {
    if (!expanded) return [];
    try { return guardianRemediationQueue(assessments, now); } catch { return null; }
  }, [assessments, now, expanded]);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now() / 1000), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!pending || selectedId !== pending.assessmentId) return;
    if (verifyRemediationQueueEntry({ assessment: assessments.find(a => a.id === selectedId) }, pending, Date.now() / 1000)) {
      onFocus(pending.findingId);
    } else setNotice("The finding changed. Refresh the assessment before reviewing it.");
    setPending(null);
  }, [pending, selectedId, assessments, onFocus]);
  async function open(entry: RemediationQueueEntry) {
    if (disabled || busy) return;
    setBusy(true); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", {
        action: "get", assessmentId: entry.assessmentId, findingId: null, payload: null,
      });
      const current = live.current;
      const local = current.assessments.find(a => a.id === entry.assessmentId);
      const time = Date.now() / 1000;
      if (current.disabled || current.selectedId !== selectedId ||
          !verifyRemediationQueueEntry(raw, entry, time) ||
          !verifyRemediationQueueEntry({ assessment: local }, entry, time)) {
        setNotice("The assessment changed. Refresh the records before reviewing it."); return;
      }
      setPending(entry); onSelect(entry.assessmentId);
    } catch { setNotice("The saved assessment could not be checked."); }
    finally { setBusy(false); }
  }
  const rows = queue?.filter(row => filter === "all" || (filter === "high"
    ? row.severity === "critical" || row.severity === "high"
    : row.timing === "overdue" || row.timing === "today" || row.timing === "unscheduled")) ?? [];
  const currentPage = Math.min(page, Math.max(0, Math.ceil(rows.length / PAGE) - 1));
  if (!assessments.length) return null;
  return <details className="candidate" onToggle={event => setExpanded(event.currentTarget.open)}><summary>Review remediation across loaded assessments</summary>
    <p className="muted">Uses up to 100 loaded assessments. Dates use UTC. Actions reflect saved assessor records and do not verify fixes.</p>
    <fieldset disabled={disabled || busy}><legend>Remediation queue</legend>
      <label>Show findings<select value={filter} onChange={event => { setFilter(event.target.value as typeof filter); setPage(0); }}>
        <option value="due">Overdue, due today or unscheduled</option><option value="high">Critical and high</option><option value="all">All unresolved</option>
      </select></label>
      {!queue ? <p role="alert">The loaded records could not be safely summarised.</p> : !rows.length ? <p>No matching unresolved findings.</p> : <>
        <p>{rows.length} matching finding(s)</p>
        <ol start={currentPage * PAGE + 1}>{rows.slice(currentPage * PAGE, (currentPage + 1) * PAGE).map(row =>
          <li key={row.findingId}><strong>{row.findingTitle}</strong> · {row.severity} · {row.assessmentTitle}<br />
            {row.due ?? "No due date"} · {row.timing} · {SECURITY_NEXT_ACTIONS[row.action]}
            <button type="button" onClick={() => void open(row)}>View saved finding</button>
          </li>)}</ol>
        {rows.length > PAGE && <div>
          <button type="button" disabled={!currentPage} onClick={() => setPage(currentPage - 1)}>Previous findings</button>
          <span> Page {currentPage + 1} of {Math.ceil(rows.length / PAGE)} </span>
          <button type="button" disabled={(currentPage + 1) * PAGE >= rows.length} onClick={() => setPage(currentPage + 1)}>Next findings</button>
        </div>}
      </>}
    </fieldset>{notice && <p role="status">{notice}</p>}
  </details>;
}
