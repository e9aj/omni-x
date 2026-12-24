import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { COVERAGE_REASON_LABELS, filterGuardianCoverage, parseGuardianScopeCoverage, type CoverageFilter, type GuardianScopeCoverage } from "./guardian-scope-coverage";
import GuardianScopeGapPlanning from "./GuardianScopeGapPlanning";

export function GuardianScopeCoverageReview({ assessment, disabled, onStage }: {
  assessment: SecurityAssessment; disabled: boolean; onStage: (text: string) => boolean;
}) {
  const [review, setReview] = useState<GuardianScopeCoverage | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState<CoverageFilter>("all");
  const [query, setQuery] = useState("");
  const generation = useRef(0);
  const live = useRef({ id: assessment.id, updated: assessment.updated, disabled });
  live.current = { id: assessment.id, updated: assessment.updated, disabled };
  useEffect(() => {
    generation.current++;
    setReview(null); setNotice(""); setBusy(false); setPage(0); setFilter("all"); setQuery("");
    return () => { generation.current++; };
  }, [assessment.id, assessment.updated, disabled]);
  async function load() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && !live.current.disabled &&
      live.current.id === assessment.id && live.current.updated === assessment.updated;
    setBusy(true); setReview(null); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", {
        action: "scope_coverage", assessmentId: assessment.id, findingId: null, payload: null,
      });
      if (current()) { setReview(parseGuardianScopeCoverage(raw, assessment)); setPage(0); setFilter("all"); setQuery(""); }
    } catch (error) { if (current()) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  const current = review?.assessment_id === assessment.id && review.updated === assessment.updated ? review : null;
  const rows = current ? filterGuardianCoverage(current.rows, filter, query) : [];
  return <section className="candidate" aria-label="Review saved assessment scope coverage">
    <h4>Scope coverage review</h4>
    <p>Compare permitted methods and targets with saved activity. This does not run checks or establish complete coverage.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void load()}>Review saved scope coverage</button>
    {current && <><p className="muted">Manual findings do not establish that a method ran. Local reviews are bounded and heuristic; imported reports remain unverified.</p>
      <label>Activity filter <select value={filter} onChange={(event) => { setFilter(event.target.value as CoverageFilter); setPage(0); }}>
        <option value="all">All activity</option><option value="missing">No saved activity</option>
        <option value="partial">Partial activity</option><option value="imports">Unverified imports</option>
      </select></label>
      <label>Find target or method <input value={query} maxLength={120} onChange={(event) => { setQuery(event.target.value); setPage(0); }} /></label>
      <p role="status">{rows.length} of {current.rows.length} scope entries shown</p>
      <ul>{rows.slice(page * 25, (page + 1) * 25).map((row) => <li key={`${row.target}:${row.method}`}>
        {row.target} · {row.method.replaceAll("_", " ")} · {row.recorded === 0 ? "No saved activity" : `${row.recorded} saved activity record(s)`}
        {row.partial > 0 && ` · ${row.partial} partial`}{row.unverified_imports > 0 && ` · ${row.unverified_imports} unverified import(s)`}
        {current.partial_reasons?.filter(reason => reason.target === row.target && reason.method === row.method).map(reason =>
          <small key={reason.reason}> · {COVERAGE_REASON_LABELS[reason.reason]} ({reason.records} record(s))</small>)}
      </li>)}</ul>
      {rows.length > 25 && <nav aria-label="Scope coverage pages">
        <button type="button" disabled={page === 0} onClick={() => setPage(p => p - 1)}>Previous page</button>
        <span> Page {page + 1} of {Math.ceil(rows.length / 25)} </span>
        <button type="button" disabled={(page + 1) * 25 >= rows.length} onClick={() => setPage(p => p + 1)}>Next page</button>
      </nav>}
      <GuardianScopeGapPlanning assessment={assessment} coverage={current} disabled={disabled} onStage={onStage} />
    </>}
    <p role="status">{notice}</p>
  </section>;
}
