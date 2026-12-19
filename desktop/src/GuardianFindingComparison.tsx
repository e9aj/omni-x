import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { compareGuardianFindings, parseGuardianFindingSnapshot, type FindingComparisonKind, type FindingComparisonRow } from "./guardian-finding-comparison";

const labels: Record<FindingComparisonKind, string> = {
  ambiguous: "Duplicate metadata · review individually", only_selected: "Only in selected assessment",
  only_current: "Only in current assessment", changed: "Recorded state or severity differs", same: "Same recorded state and severity",
};
const PAGE_SIZE = 25;

export function GuardianFindingComparison({ assessment, assessments, disabled, onFocus }: {
  assessment: SecurityAssessment; assessments: SecurityAssessment[]; disabled: boolean; onFocus: (id: string) => void;
}) {
  const [otherId, setOtherId] = useState("");
  const [result, setResult] = useState<{ otherId: string; otherUpdated: number; currentUpdated: number; rows: FindingComparisonRow[] } | null>(null);
  const [filter, setFilter] = useState<FindingComparisonKind | "all">("all");
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const other = assessments.find((item) => item.id === otherId && item.id !== assessment.id);
  const current = result && other && result.otherId === other.id && result.otherUpdated === other.updated && result.currentUpdated === assessment.updated ? result : null;
  const rows = current?.rows.filter((row) => filter === "all" || row.kind === filter) ?? [];

  async function compare() {
    if (disabled || busy || !other) return;
    setBusy(true); setResult(null); setNotice(""); setFilter("all"); setPage(0);
    try {
      async function load(item: SecurityAssessment) {
        const raw: unknown = await invoke("backend_security_workspace", { action: "get", assessmentId: item.id, findingId: null, payload: null });
        return parseGuardianFindingSnapshot(raw, item);
      }
      const [before, after] = await Promise.all([load(other), load(assessment)]);
      setResult({ otherId: other.id, otherUpdated: other.updated, currentUpdated: assessment.updated, rows: compareGuardianFindings(before, after) });
    } catch (error) { setNotice(error instanceof Error ? error.message : "Comparison could not be loaded. Refresh the assessments and try again."); }
    finally { setBusy(false); }
  }

  if (assessments.length < 2) return null;
  return <details className="candidate">
    <summary>Compare saved findings across assessments</summary>
    <p className="muted">Compare exact target, source and title metadata from two saved records. Matches are candidates only. A missing record does not establish a fix, and differing states do not verify remediation. Notes and evidence text are excluded.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Saved finding comparison</legend>
      <label>Selected assessment<select value={otherId} onChange={(event) => { setOtherId(event.target.value); setResult(null); setNotice(""); setPage(0); setFilter("all"); }}>
        <option value="">Choose a different saved assessment</option>
        {assessments.filter((item) => item.id !== assessment.id).map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select></label>
      <button type="button" disabled={!other} onClick={() => void compare()}>Compare saved finding metadata</button>
      {result && !current && <p role="status">An assessment changed. Refresh and compare again.</p>}
      {current && <>
        <p>{other?.title} → {assessment.title} · {current.rows.length} distinct metadata group(s)</p>
        <ul>{(Object.keys(labels) as FindingComparisonKind[]).map((kind) => <li key={kind}>{labels[kind]} · {current.rows.filter((row) => row.kind === kind).length}</li>)}</ul>
        <label>Show comparison groups<select value={filter} onChange={(event) => { setFilter(event.target.value as FindingComparisonKind | "all"); setPage(0); }}>
          <option value="all">All groups</option>{(Object.keys(labels) as FindingComparisonKind[]).map((kind) => <option value={kind} key={kind}>{labels[kind]}</option>)}
        </select></label>
        {rows.length === 0 ? <p>No matching groups.</p> : <ol start={page * PAGE_SIZE + 1}>{rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((row) => {
          const describe = (findings: typeof row.selected) => findings.length === 1 ? `${findings[0].severity} · ${findings[0].state.replaceAll("_", " ")}` : `${findings.length} record(s)`;
          return <li key={JSON.stringify([row.target, row.source, row.title])}><strong>{row.title}</strong> · {labels[row.kind]}<br />
            {row.target} · {row.source}<br />Selected: {describe(row.selected)} · Current: {describe(row.current)}
            {row.current.slice(0, PAGE_SIZE).map((finding, index) => <button type="button" key={finding.id} onClick={() => onFocus(finding.id)}>
              {row.current.length === 1 ? "View current finding" : `View current record ${index + 1} · ${finding.severity} · ${finding.state.replaceAll("_", " ")}`}
            </button>)}
            {row.current.length > PAGE_SIZE && <p>Inspect remaining records in the current assessment’s findings list.</p>}
          </li>;
        })}</ol>}
        {rows.length > PAGE_SIZE && <div><button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous groups</button>
          <span> Page {page + 1} of {Math.ceil(rows.length / PAGE_SIZE)} </span>
          <button type="button" disabled={(page + 1) * PAGE_SIZE >= rows.length} onClick={() => setPage(page + 1)}>Next groups</button></div>}
      </>}
    </fieldset>
    {notice && <p role="alert">{notice}</p>}
  </details>;
}
