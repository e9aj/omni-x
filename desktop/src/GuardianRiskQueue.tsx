import { useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { guardianRiskQueue, verifyGuardianRiskQueueEntry, type RiskQueueEntry } from "./guardian-risk-queue";

const PAGE_SIZE = 20;

export default function GuardianRiskQueue({ assessments, selectedId, disabled, onSelect, onFocus, onRefresh }: {
  assessments: SecurityAssessment[]; selectedId: string; disabled: boolean;
  onSelect: (id: string) => void; onFocus: (id: string) => void; onRefresh: () => Promise<unknown>;
}) {
  const [filter, setFilter] = useState<"due" | "upcoming" | "all">("due");
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState<RiskQueueEntry | null>(null);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const live = useRef({ assessments, disabled, selectedId });
  live.current = { assessments, disabled, selectedId };
  const queue = useMemo(() => {
    try { return guardianRiskQueue(assessments, now); } catch { return null; }
  }, [assessments, now]);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now() / 1000), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  const rows = queue?.filter((row) => filter === "all" || (filter === "upcoming" ? row.timing === "upcoming" : row.timing !== "upcoming")) ?? [];
  const currentPage = Math.min(page, Math.max(0, Math.ceil(rows.length / PAGE_SIZE) - 1));
  useEffect(() => {
    if (!pending || selectedId !== pending.assessmentId) return;
    const assessment = assessments.find((item) => item.id === selectedId);
    if (assessment?.updated === pending.assessmentUpdated &&
        assessment.findings.some((finding) => finding.id === pending.findingId && finding.updated === pending.findingUpdated)) {
      onFocus(pending.findingId);
    } else setNotice("The finding changed. Refresh the queue before reviewing it.");
    setPending(null);
  }, [pending, selectedId, assessments, onFocus]);

  async function open(entry: RiskQueueEntry) {
    if (disabled || busy) return;
    setBusy(true); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", {
        action: "get", assessmentId: entry.assessmentId, findingId: null, payload: null,
      });
      const local = live.current.assessments.find((item) => item.id === entry.assessmentId);
      if (live.current.disabled || live.current.selectedId !== selectedId || !local || local.updated !== entry.assessmentUpdated ||
          !verifyGuardianRiskQueueEntry(raw, entry, Date.now() / 1000)) {
        setNotice("The assessment or authorisation changed. Refresh the queue before reviewing it."); return;
      }
      setPending(entry);
      onSelect(entry.assessmentId);
    } catch { setNotice("The saved assessment could not be checked. Refresh the queue and try again."); }
    finally { setBusy(false); }
  }
  async function refresh() {
    if (disabled || busy) return;
    setBusy(true); setNotice(""); setPending(null);
    try { await onRefresh(); setPage(0); setNotice("Assessment records refreshed."); }
    catch { setNotice("Assessment records could not be refreshed."); }
    finally { setBusy(false); }
  }
  if (!assessments.length) return null;
  return <details className="candidate">
    <summary>Review accepted risks across loaded assessments</summary>
    <p className="muted">Uses the most recently loaded assessment records (up to 100). Dates are compared in UTC. Acceptance is an owner decision and does not verify a fix.</p>
    <fieldset disabled={disabled || busy}><legend>Accepted-risk review queue</legend>
      <button type="button" onClick={() => void refresh()}>Refresh assessment records</button>
      <label>Review timing<select value={filter} onChange={(event) => { setFilter(event.target.value as typeof filter); setPage(0); }}>
        <option value="due">Missing date, overdue or due today</option><option value="upcoming">Upcoming</option><option value="all">All accepted risks</option>
      </select></label>
      {!queue ? <p role="alert">The loaded records could not be safely summarised. Refresh the assessments.</p> :
        !rows.length ? <p>No accepted risks match this timing in the loaded records.</p> : <>
          <p>{rows.length} matching accepted risk(s)</p>
          <ol start={currentPage * PAGE_SIZE + 1}>{rows.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE).map((entry) => <li key={entry.findingId}>
            <strong>{entry.findingTitle}</strong> · {entry.severity} · {entry.assessmentTitle}<br />
            {entry.timing === "missing" ? "Review date missing" : `${entry.timing === "today" ? "Due today" : entry.timing} · ${entry.due}`}
            {entry.access === "closed" ? " · Closed assessment; changes unavailable" :
              entry.access === "renew_authorisation" ? " · Renew assessment authorisation before reviewing" : ""}
            <button type="button" onClick={() => void open(entry)}>View saved finding</button>
          </li>)}</ol>
          {rows.length > PAGE_SIZE && <div>
            <button type="button" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>Previous risks</button>
            <span> Page {currentPage + 1} of {Math.ceil(rows.length / PAGE_SIZE)} </span>
            <button type="button" disabled={(currentPage + 1) * PAGE_SIZE >= rows.length} onClick={() => setPage(currentPage + 1)}>Next risks</button>
          </div>}
        </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
