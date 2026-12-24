import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import GuardianRetestInspection from "./GuardianRetestInspection";
import GuardianRiskInspection from "./GuardianRiskInspection";
import GuardianPlanInspection from "./GuardianPlanInspection";
import GuardianRetestComparison from "./GuardianRetestComparison";
import GuardianFindingLineage from "./GuardianFindingLineage";
import { FINDING_HISTORY_LABELS, parseFindingHistory, type FindingHistoryPage } from "./guardian-finding-history";
import type { SecurityAssessment } from "./security-types";

export default function GuardianFindingHistory({ assessment, findingId, updated, disabled, carried, onStage }: {
  assessment: SecurityAssessment; findingId: string; updated: number; disabled: boolean; carried: boolean;
  onStage: (text: string) => boolean;
}) {
  const assessmentId = assessment.id;
  const [page, setPage] = useState<FindingHistoryPage | null>(null);
  const [events, setEvents] = useState<FindingHistoryPage["events"]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const identity = useRef({ assessmentId, findingId, updated, disabled });
  identity.current = { assessmentId, findingId, updated, disabled };
  useEffect(() => {
    ++generation.current;
    setPage(null); setEvents([]); setBusy(false); setError("");
    return () => { ++generation.current; };
  }, [assessmentId, findingId, updated]);
  async function load(before: number | null) {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && !identity.current.disabled &&
      identity.current.assessmentId === assessmentId && identity.current.findingId === findingId &&
      identity.current.updated === updated;
    setBusy(true); setError("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", { action: "finding_history",
        assessmentId, findingId, payload: { before, expected_updated: updated } });
      const next = parseFindingHistory(raw, assessmentId, findingId, updated, before);
      if (!current()) return;
      setEvents((prior) => before === null ? next.events : [...prior, ...next.events]);
      setPage(next);
    } catch { if (current()) setError("History could not be loaded. Refresh the assessment if the finding changed."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Finding decision history</summary>
    <p className="muted">Saved decisions only. Owner notes and evidence text are omitted. These events do not independently verify a fix.</p>
    {carried && <GuardianFindingLineage assessmentId={assessmentId} findingId={findingId} updated={updated} disabled={disabled} />}
    {!page && <button type="button" disabled={disabled || busy} onClick={() => void load(null)}>Load finding history</button>}
    {page && page.assessment_id === assessmentId && page.finding_id === findingId && page.updated === updated && <><p>Finding recorded {new Date(page.finding_created * 1000).toLocaleString()}.</p>
      <p className="muted">{events.length} saved decision(s) loaded. Load older decisions to include their retests in comparison.</p>
      <GuardianRetestComparison assessment={assessment} findingId={findingId} updated={updated}
        events={events} disabled={disabled || busy} onStage={onStage} />
      {events.length ? <ol>{events.map((event) => <li key={event.id}>
        {new Date(event.created * 1000).toLocaleString()} · {FINDING_HISTORY_LABELS[event.kind]}
        {event.state && ` · ${event.state.replaceAll("_", " ")}`}
        {event.cause && ` · ${event.from_state} · ${event.cause.replaceAll("_", " ")}`}
        {event.outcome && ` · owner observed ${event.outcome}`}
        {event.changed_fields && ` · ${event.changed_fields.join(", ")} · fresh triage required`}
        {event.due_date && ` · due ${event.due_date}`}{event.review_due_date && ` · review by ${event.review_due_date}`}
        {event.verification_note_recorded && " · user verification note recorded"}
        {event.due_change_reason_recorded && " · due-date change reason recorded"}
        {event.kind === "finding_retest_recorded" && event.outcome && <GuardianRetestInspection
          assessmentId={assessmentId} findingId={findingId} updated={updated} eventId={event.id} outcome={event.outcome} disabled={disabled} />}
        {event.kind === "finding_remediation_updated" && <GuardianPlanInspection
          assessmentId={assessmentId} findingId={findingId} updated={updated} eventId={event.id}
          created={event.created} due={event.due_date} disabled={disabled} />}
        {(event.kind === "finding_risk_accepted" || event.kind === "finding_risk_reviewed") && <GuardianRiskInspection
          assessmentId={assessmentId} findingId={findingId} updated={updated} eventId={event.id} kind={event.kind}
          created={event.created} due={event.review_due_date} disabled={disabled} />}
      </li>)}</ol> : <p>No per-finding decisions are recorded. Imported or locally generated findings may lack a creation event.</p>}
      {page.next_before !== null && <button type="button" disabled={disabled || busy} onClick={() => void load(page.next_before)}>Load older decisions</button>}
    </>}
    {error && <p role="alert">{error}</p>}
  </details>;
}
