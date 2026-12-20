import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { parseGuardianScopeCoverage, type GuardianScopeCoverage } from "./guardian-scope-coverage";
import GuardianScopeGapPlanning from "./GuardianScopeGapPlanning";

export function GuardianScopeCoverageReview({ assessment, disabled, onStage }: {
  assessment: SecurityAssessment; disabled: boolean; onStage: (text: string) => boolean;
}) {
  const [review, setReview] = useState<GuardianScopeCoverage | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() {
    if (disabled || busy) return;
    setBusy(true); setReview(null); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", {
        action: "scope_coverage", assessmentId: assessment.id, findingId: null, payload: null,
      });
      setReview(parseGuardianScopeCoverage(raw, assessment));
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  const current = review?.assessment_id === assessment.id && review.updated === assessment.updated ? review : null;
  return <section className="candidate" aria-label="Review saved assessment scope coverage">
    <h4>Scope coverage review</h4>
    <p>Compare permitted methods and targets with saved activity. This does not run checks or establish complete coverage.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void load()}>Review saved scope coverage</button>
    {current && <><p className="muted">Manual findings do not establish that a method ran. Local reviews are bounded and heuristic; imported reports remain unverified.</p>
      <ul>{current.rows.map((row) => <li key={`${row.target}:${row.method}`}>
        {row.target} · {row.method.replaceAll("_", " ")} · {row.recorded === 0 ? "No saved activity" : `${row.recorded} saved activity record(s)`}
        {row.partial > 0 && ` · ${row.partial} partial`}{row.unverified_imports > 0 && ` · ${row.unverified_imports} unverified import(s)`}
      </li>)}</ul>
      <GuardianScopeGapPlanning assessment={assessment} coverage={current} disabled={disabled} onStage={onStage} />
    </>}
    <p role="status">{notice}</p>
  </section>;
}
