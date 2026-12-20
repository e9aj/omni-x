import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { parseSecurityClosureReview, type SecurityClosureReview } from "./security-closure-review";
import { guardianClosureHandoff } from "./guardian-closure-handoff";
import type { guardianClosureExceptions } from "./guardian-closure-exceptions";

type Exceptions = ReturnType<typeof guardianClosureExceptions>;
type Draft = ReturnType<typeof guardianClosureHandoff>;
const PAGE = 15;

export default function GuardianClosureHandoff({ assessment, review, exceptions, disabled, onStage }: {
  assessment: SecurityAssessment; review: SecurityClosureReview; exceptions: Exceptions;
  disabled: boolean; onStage: (text: string) => boolean;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [preview, setPreview] = useState<Draft | null>(null);
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ assessment, review, selected, disabled });
  live.current = { assessment, review, selected, disabled };
  useEffect(() => {
    generation.current++; setSelected([]); setPreview(null); setPage(0); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [assessment.id, assessment.updated, review.snapshot_sha256, review.as_of_utc, disabled]);
  const eligible = ["authorised", "active", "paused"].includes(assessment.state) &&
    typeof assessment.authorization_expires === "number" && assessment.authorization_expires > Date.now() / 1000;

  async function prepare(stage: boolean) {
    if (disabled || busy || !selected.length || (stage && !preview)) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && !live.current.disabled &&
      live.current.assessment.id === assessment.id && live.current.assessment.updated === assessment.updated &&
      live.current.review.snapshot_sha256 === review.snapshot_sha256 &&
      live.current.review.as_of_utc === review.as_of_utc && JSON.stringify(live.current.selected) === JSON.stringify(selected);
    setBusy(true); setNotice("");
    try {
      const request = (action: string) => invoke<unknown>("backend_security_workspace", {
        action, assessmentId: assessment.id, findingId: null, payload: null,
      });
      const [rawAssessment, worklist, rawReview] = await Promise.all([
        request("get"), request("remediation_worklist"), request("closure_review"),
      ]);
      if (!current()) return;
      const saved = (rawAssessment as { assessment?: SecurityAssessment })?.assessment;
      if (!saved || saved.id !== assessment.id || saved.updated !== assessment.updated) throw new Error("stale");
      const latest = parseSecurityClosureReview(rawReview, assessment.id, assessment.state, assessment.updated);
      if (latest.snapshot_sha256 !== review.snapshot_sha256 || latest.as_of_utc !== review.as_of_utc) throw new Error("stale");
      const expected = guardianClosureHandoff(assessment, review, worklist, selected);
      const fresh = guardianClosureHandoff(saved, latest, worklist, selected);
      if (expected.revision !== fresh.revision || expected.text !== fresh.text ||
          (stage && (!preview || preview.revision !== fresh.revision || preview.text !== fresh.text))) throw new Error("stale");
      if (stage) {
        if (onStage(fresh.text)) { setSelected([]); setPreview(null); setNotice("Draft opened in Task Queue. Nothing was queued or executed."); }
      } else { setPreview(fresh); setNotice("Review the exact draft before opening it in Task Queue."); }
    } catch {
      if (current()) { setPreview(null); setNotice("The closure evidence or authorisation changed. Refresh and review it again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  if (!exceptions.length) return null;
  return <section className="candidate" aria-label="Prepare closure follow-up">
    <h5>Prepare closure follow-up</h5>
    <p className="muted">Select up to ten unresolved findings or due accepted-risk reviews. The draft contains IDs, severity, status and dates only. No work is queued or executed.</p>
    {!eligible && <p role="note">Current assessment authorisation is required to prepare a follow-up.</p>}
    <fieldset disabled={disabled || busy || !eligible}><legend>Closure exceptions · {selected.length} selected</legend>
      {exceptions.slice(page * PAGE, (page + 1) * PAGE).map(row => <label className="checkbox-row" key={row.id}>
        <input type="checkbox" checked={selected.includes(row.id)} disabled={selected.length >= 10 && !selected.includes(row.id)}
          onChange={event => {
            const checked = event.target.checked;
            setSelected(items => checked ? [...items, row.id] : items.filter(id => id !== row.id)); setPreview(null); setNotice("");
          }} /> {row.title} · {row.severity} · {row.reason === "unresolved" ? "unresolved" : "accepted-risk review due"}
      </label>)}
      {exceptions.length > PAGE && <div><button type="button" disabled={!page} onClick={() => setPage(page - 1)}>Previous exceptions</button>
        <span> Page {page + 1} of {Math.ceil(exceptions.length / PAGE)} </span>
        <button type="button" disabled={(page + 1) * PAGE >= exceptions.length} onClick={() => setPage(page + 1)}>Next exceptions</button></div>}
      <button type="button" disabled={!selected.length} onClick={() => void prepare(false)}>Preview selected follow-up</button>
      {preview && <><label>Exact Task Queue draft<textarea readOnly className="document-preview" value={preview.text} /></label>
        <button type="button" onClick={() => void prepare(true)}>Open reviewed follow-up in Task Queue</button>
        <button type="button" onClick={() => setPreview(null)}>Discard preview</button></>}
      <button type="button" disabled={!selected.length} onClick={() => { setSelected([]); setPreview(null); setNotice(""); }}>Clear selection</button>
    </fieldset>
    <p role="status">{notice}</p>
  </section>;
}
