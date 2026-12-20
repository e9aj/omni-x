import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseAssessmentTimeline, TIMELINE_CATEGORIES, TIMELINE_LABELS, type AuthorisationChain, type AuthorisationEvidence, type TimelineCategory, type TimelinePage } from "./guardian-assessment-timeline";

const CHAIN_LABELS: Record<AuthorisationChain["status"], string> = {
  consistent: "Recorded expiry transitions agree with the current expiry.",
  incomplete: "The recorded history is incomplete. The full expiry chain cannot be established.",
  inconsistent: "Recorded expiry transitions disagree. Review the assessment and its authorisation separately.",
  unavailable: "The history exceeds the review limit. Its consistency could not be checked.",
  no_recorded_attestation: "No expiry or attestation transition is recorded.",
};

export default function GuardianAssessmentTimeline({ assessmentId, updated, disabled }: {
  assessmentId: string; updated: number; disabled: boolean;
}) {
  const [page, setPage] = useState<TimelinePage | null>(null);
  const [category, setCategory] = useState<TimelineCategory>("all");
  const [events, setEvents] = useState<TimelinePage["events"]>([]);
  const [evidence, setEvidence] = useState<Record<number, AuthorisationEvidence["detail"]>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    generation.current++;
    setPage(null); setEvents([]); setEvidence({}); setBusy(false); setError("");
    return () => { generation.current++; };
  }, [assessmentId, updated]);
  async function load(before: number | null) {
    if (disabled || busy) return;
    const request = generation.current;
    setBusy(true); setError("");
    try {
      const includeEvidence = category === "authorisation";
      const raw: unknown = await invoke("backend_security_workspace", { action: "assessment_timeline",
        assessmentId, findingId: null, payload: { before, expected_updated: updated, category,
          ...(includeEvidence ? { authorisation_evidence: true } : {}) } });
      const next = parseAssessmentTimeline(raw, assessmentId, updated, before, category, includeEvidence);
      if (request !== generation.current) return;
      setEvents((prior) => before === null ? next.events : [...prior, ...next.events]);
      const details = Object.fromEntries((next.authorisation_evidence ?? []).map((entry) => [entry.id, entry.detail]));
      setEvidence((prior) => before === null ? details : { ...prior, ...details });
      setPage(next);
    } catch { if (request === generation.current) setError("Activity could not be loaded. Refresh the assessment if it changed."); }
    finally { if (request === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Assessment activity timeline</summary>
    <p className="muted">Saved activity only. Free-text notes and target details are omitted. Authorisation expiry records are owner attestations and are not independently verified.</p>
    <label>Activity category<select value={category} disabled={busy || disabled} onChange={(event) => {
      setCategory(event.target.value as TimelineCategory); setPage(null); setEvents([]); setEvidence({}); setError("");
    }}>{Object.entries(TIMELINE_CATEGORIES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
    {!page && <button type="button" disabled={disabled || busy} onClick={() => void load(null)}>Load assessment activity</button>}
    {page && <>{page.authorisation_chain && <div className="candidate" aria-label="Recorded expiry chain review">
      <strong>Recorded expiry chain</strong>
      <p>{CHAIN_LABELS[page.authorisation_chain.status]}</p>
      <p>{page.authorisation_chain.current_expiry !== null
        ? `Current recorded expiry: ${new Date(page.authorisation_chain.current_expiry * 1000).toLocaleString()}`
        : "No valid current expiry recorded."}
        {page.authorisation_chain.events !== null && ` · ${page.authorisation_chain.events} recorded transition(s)`}</p>
      <p className="muted">This checks saved expiry values only. It cannot verify the owner’s authority, scope or current permission to test.</p>
    </div>}
    {events.length ? <ol>{events.map((event) => <li key={event.id}>
      {new Date(event.created * 1000).toLocaleString()} · {TIMELINE_LABELS[event.kind]}
      {category === "authorisation" && (event.kind === "authorization_renewed" || event.kind === "draft_authorised") &&
        <div>{evidence[event.id] ? <>
          {evidence[event.id]!.previous_expiry !== null && <>Previous expiry {new Date(evidence[event.id]!.previous_expiry! * 1000).toLocaleString()} · </>}
          Recorded expiry {new Date(evidence[event.id]!.expiry * 1000).toLocaleString()} · owner attested
        </> : "Expiry evidence unavailable."}</div>}
    </li>)}</ol> : <p>No activity recorded.</p>}
      {page.next_before !== null && <button type="button" disabled={disabled || busy} onClick={() => void load(page.next_before)}>Load older activity</button>}
    </>}
    {error && <p role="alert">{error}</p>}
  </details>;
}
