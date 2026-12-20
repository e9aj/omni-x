import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { parseSecurityClosureReview, type SecurityClosureReview } from "./security-closure-review";
import { guardianClosureExceptions } from "./guardian-closure-exceptions";
import GuardianClosureHandoff from "./GuardianClosureHandoff";

export default function GuardianClosureExceptions({ assessment, review, disabled, onFocus, onStage }: {
  assessment: SecurityAssessment; review: SecurityClosureReview; disabled: boolean; onFocus: (id: string) => void;
  onStage: (text: string) => boolean;
}) {
  const [rows, setRows] = useState<ReturnType<typeof guardianClosureExceptions> | null>(null);
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ assessment, review, disabled });
  live.current = { assessment, review, disabled };
  useEffect(() => {
    ++generation.current; setRows(null); setPage(0); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [assessment.id, assessment.updated, review.snapshot_sha256, review.as_of_utc]);

  async function load() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setRows(null); setPage(0); setNotice("");
    try {
      const request = (action: string) => invoke<unknown>("backend_security_workspace", {
        action, assessmentId: assessment.id, findingId: null, payload: null,
      });
      const worklist = await request("remediation_worklist");
      const latest = parseSecurityClosureReview(await request("closure_review"), assessment.id, assessment.state, assessment.updated);
      if (ticket !== generation.current || live.current.disabled) return;
      const current = live.current;
      if (latest.snapshot_sha256 !== review.snapshot_sha256 || latest.as_of_utc !== review.as_of_utc ||
          current.review.snapshot_sha256 !== review.snapshot_sha256 || current.assessment.updated !== assessment.updated) {
        throw new Error("stale");
      }
      setRows(guardianClosureExceptions(current.assessment, latest, worklist));
    } catch {
      if (ticket === generation.current) setNotice("The closure snapshot changed or could not be verified. Review closure again.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  const pageSize = 20;
  return <details className="candidate">
    <summary>Inspect closure exceptions</summary>
    <p className="muted">Review unresolved findings and accepted risks with a missing or due review date. These saved owner records do not independently establish a fix.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void load()}>Load reviewed closure exceptions</button>
    {rows && (rows.length ? <>
      <ol start={page * pageSize + 1}>{rows.slice(page * pageSize, (page + 1) * pageSize).map((row) => <li key={row.id}>
        <strong>{row.title}</strong> · {row.severity} · {row.reason === "unresolved" ? "Unresolved" : "Accepted-risk review due"}
        {row.due ? ` · ${row.due}` : " · No date recorded"}
        <button type="button" disabled={disabled || busy} onClick={() => {
          if (live.current.disabled || live.current.assessment.updated !== assessment.updated ||
              live.current.review.snapshot_sha256 !== review.snapshot_sha256) return;
          onFocus(row.id);
        }}>View saved finding</button>
      </li>)}</ol>
      {rows.length > pageSize && <div>
        <button type="button" disabled={!page || disabled} onClick={() => setPage(page - 1)}>Previous exceptions</button>
        <span> Page {page + 1} of {Math.ceil(rows.length / pageSize)} </span>
        <button type="button" disabled={(page + 1) * pageSize >= rows.length || disabled} onClick={() => setPage(page + 1)}>Next exceptions</button>
      </div>}
      <GuardianClosureHandoff assessment={assessment} review={review} exceptions={rows} disabled={disabled} onStage={onStage} />
    </> : <p>No closure exceptions in this reviewed snapshot.</p>)}
    {notice && <p role="alert">{notice}</p>}
  </details>;
}
