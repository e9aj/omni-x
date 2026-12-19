import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { parseGuardianScopeCoverage } from "./guardian-scope-coverage";
import { compareGuardianCoverage, type CoverageComparisonRow } from "./guardian-coverage-comparison";

/** Read-only comparison of two independently revision-bound saved assessments. */
export function GuardianCoverageComparison({ assessment, assessments, disabled }: {
  assessment: SecurityAssessment; assessments: SecurityAssessment[]; disabled: boolean;
}) {
  const [otherId, setOtherId] = useState("");
  const [result, setResult] = useState<{ otherId: string; otherUpdated: number; currentUpdated: number; rows: CoverageComparisonRow[] } | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const other = assessments.find((item) => item.id === otherId && item.id !== assessment.id);
  const current = result && other && result.otherId === other.id && result.otherUpdated === other.updated && result.currentUpdated === assessment.updated ? result : null;
  async function compare() {
    if (disabled || busy || !other) return;
    setBusy(true); setResult(null); setNotice("");
    try {
      async function load(item: SecurityAssessment) {
        const raw: unknown = await invoke("backend_security_workspace", {
          action: "scope_coverage", assessmentId: item.id, findingId: null, payload: null,
        });
        return parseGuardianScopeCoverage(raw, item);
      }
      const [before, after] = await Promise.all([load(other), load(assessment)]);
      setResult({ otherId: other.id, otherUpdated: other.updated, currentUpdated: assessment.updated,
        rows: compareGuardianCoverage(before, after) });
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  if (assessments.length < 2) return null;
  return <section className="candidate" aria-label="Compare saved assessment coverage">
    <h4>Compare saved assessment coverage</h4>
    <p>Compare recorded activity for matching targets and methods. Counts do not establish security or equivalent test depth.</p>
    <label>Comparison assessment<select value={otherId} disabled={disabled || busy} onChange={(event) => {
      setOtherId(event.target.value); setResult(null); setNotice("");
    }}><option value="">Choose a saved assessment</option>{assessments.filter((item) => item.id !== assessment.id)
      .map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
    <button type="button" disabled={disabled || busy || !other} onClick={() => void compare()}>Compare saved activity</button>
    {current && <><p>{other?.title} → {assessment.title}</p><ul>{current.rows.map((row) => {
      const describe = (value: typeof row.before) => value ? `${value.recorded} recorded, ${value.partial} partial, ${value.unverified_imports} unverified imports` : "Outside saved scope";
      return <li key={JSON.stringify([row.target, row.method])}>{row.target} · {row.method.replaceAll("_", " ")}<br />
        Selected: {describe(row.before)} · Current: {describe(row.after)}</li>;
    })}</ul></>}
    <p role="status">{notice}</p>
  </section>;
}
