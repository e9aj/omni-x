import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseAssessmentTimeline, TIMELINE_CATEGORIES, TIMELINE_LABELS, type TimelineCategory, type TimelinePage } from "./guardian-assessment-timeline";

export default function GuardianAssessmentTimeline({ assessmentId, updated, disabled }: {
  assessmentId: string; updated: number; disabled: boolean;
}) {
  const [page, setPage] = useState<TimelinePage | null>(null);
  const [category, setCategory] = useState<TimelineCategory>("all");
  const [events, setEvents] = useState<TimelinePage["events"]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function load(before: number | null) {
    if (disabled || busy) return;
    setBusy(true); setError("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", { action: "assessment_timeline",
        assessmentId, findingId: null, payload: { before, expected_updated: updated, category } });
      const next = parseAssessmentTimeline(raw, assessmentId, updated, before, category);
      setEvents((prior) => before === null ? next.events : [...prior, ...next.events]);
      setPage(next);
    } catch { setError("Activity could not be loaded. Refresh the assessment if it changed."); }
    finally { setBusy(false); }
  }
  return <details className="candidate">
    <summary>Assessment activity timeline</summary>
    <p className="muted">Saved activity only. Free-text notes and target details are omitted. These records do not independently verify findings or fixes.</p>
    <label>Activity category<select value={category} disabled={busy || disabled} onChange={(event) => {
      setCategory(event.target.value as TimelineCategory); setPage(null); setEvents([]); setError("");
    }}>{Object.entries(TIMELINE_CATEGORIES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
    {!page && <button type="button" disabled={disabled || busy} onClick={() => void load(null)}>Load assessment activity</button>}
    {page && <>{events.length ? <ol>{events.map((event) => <li key={event.id}>
      {new Date(event.created * 1000).toLocaleString()} · {TIMELINE_LABELS[event.kind]}
    </li>)}</ol> : <p>No activity recorded.</p>}
      {page.next_before !== null && <button type="button" disabled={disabled || busy} onClick={() => void load(page.next_before)}>Load older activity</button>}
    </>}
    {error && <p role="alert">{error}</p>}
  </details>;
}
