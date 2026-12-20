import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import type { GuardianScopeCoverage } from "./guardian-scope-coverage";
import { guardianScopeGapDraft, guardianScopeGapKey, guardianScopeGapRows } from "./guardian-scope-gap-draft";

const PAGE = 15;
type Draft = ReturnType<typeof guardianScopeGapDraft>;

export default function GuardianScopeGapPlanning({ assessment, coverage, disabled, onStage }: {
  assessment: SecurityAssessment; coverage: GuardianScopeCoverage; disabled: boolean; onStage: (text: string) => boolean;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [preview, setPreview] = useState<Draft | null>(null);
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ assessment, coverage, selected, disabled });
  live.current = { assessment, coverage, selected, disabled };
  useEffect(() => {
    generation.current++; setSelected([]); setPreview(null); setPage(0); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [assessment.id, assessment.updated]);
  const gaps = guardianScopeGapRows(coverage);
  const eligible = ["authorised", "active", "paused"].includes(assessment.state) &&
    !!assessment.authorization_expires && assessment.authorization_expires > Date.now() / 1000;

  async function review(stage: boolean) {
    if (disabled || busy || !selected.length || (stage && !preview)) return;
    const ticket = ++generation.current;
    const revision = assessment.updated;
    const id = assessment.id;
    const current = () => ticket === generation.current && !live.current.disabled &&
      live.current.assessment.id === id && live.current.assessment.updated === revision &&
      live.current.coverage === coverage &&
      JSON.stringify(live.current.selected) === JSON.stringify(selected);
    setBusy(true); setNotice("");
    try {
      const expected = guardianScopeGapDraft(assessment, coverage, selected);
      const raw: unknown = await invoke("backend_security_workspace", {
        action: "scope_coverage", assessmentId: id, findingId: null, payload: null,
      });
      if (!current()) return;
      const fresh = guardianScopeGapDraft(live.current.assessment, raw, selected);
      if (fresh.revision !== expected.revision || fresh.text !== expected.text ||
          (stage && (!preview || fresh.revision !== preview.revision || fresh.text !== preview.text))) {
        throw new Error("Saved scope activity changed. Refresh and review it again.");
      }
      if (stage) {
        if (onStage(fresh.text)) {
          setPreview(null); setSelected([]); setNotice("Draft opened in Task Queue. Nothing was queued or executed.");
        }
      } else {
        setPreview(fresh); setNotice("Review the exact planning draft before opening it in Task Queue.");
      }
    } catch {
      if (current()) {
        setPreview(null); setNotice("The saved scope activity could not be verified. Refresh and review it again.");
      }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  if (!gaps.length) return <p className="muted">No missing, partial or unverified activity rows to include in a plan. This does not establish complete coverage.</p>;
  return <section className="candidate" aria-label="Plan saved scope coverage gaps">
    <h5>Plan follow-up for scope gaps</h5>
    <p className="muted">Select up to five saved scope rows with no recorded activity, partial activity or unverified imports. The draft includes the selected target names and methods. It requests manual review planning only and cannot run checks or change scope.</p>
    {!eligible && <p role="note">Renew authorisation before preparing a scope plan.</p>}
    <fieldset disabled={disabled || busy || !eligible}>
      <legend>Scope rows · {selected.length} selected</legend>
      {gaps.slice(page * PAGE, (page + 1) * PAGE).map(row => {
        const key = guardianScopeGapKey(row.target, row.method);
        return <label className="checkbox-row" key={key}><input type="checkbox" checked={selected.includes(key)}
          disabled={selected.length >= 5 && !selected.includes(key)} onChange={event => {
            const checked = event.target.checked;
            setSelected(items => checked ? [...items, key] : items.filter(item => item !== key)); setPreview(null); setNotice("");
          }} /> {row.target} · {row.method.replaceAll("_", " ")} · {row.recorded} recorded, {row.partial} partial, {row.unverified_imports} unverified</label>;
      })}
      {gaps.length > PAGE && <div>
        <button type="button" disabled={!page} onClick={() => setPage(page - 1)}>Previous scope rows</button>
        <span> Page {page + 1} of {Math.ceil(gaps.length / PAGE)} </span>
        <button type="button" disabled={(page + 1) * PAGE >= gaps.length} onClick={() => setPage(page + 1)}>Next scope rows</button>
      </div>}
      <button type="button" disabled={!selected.length} onClick={() => void review(false)}>Preview selected scope plan</button>
      {preview && <>
        <label>Exact Task Queue draft<textarea className="document-preview" readOnly value={preview.text} /></label>
        <button type="button" onClick={() => void review(true)}>Open reviewed scope plan in Task Queue</button>
        <button type="button" onClick={() => setPreview(null)}>Discard plan preview</button>
      </>}
      <button type="button" disabled={!selected.length} onClick={() => { setSelected([]); setPreview(null); setNotice(""); }}>Clear selection</button>
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
