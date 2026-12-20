import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { guardianWorklistActionDraft } from "./guardian-worklist-draft";
import type { SecurityAssessment, SecurityRemediationWorklist } from "./security-types";

export default function GuardianWorklistTaskDraft({ assessment, worklist, disabled, onStage }: {
  assessment: SecurityAssessment; worklist: SecurityRemediationWorklist; disabled: boolean; onStage: (text: string) => boolean;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [preview, setPreview] = useState<ReturnType<typeof guardianWorklistActionDraft> | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ assessment, worklist, disabled });
  live.current = { assessment, worklist, disabled };
  useEffect(() => {
    ++generation.current;
    setBusy(false); setSelected([]); setPreview(null); setNotice("");
    return () => { ++generation.current; };
  }, [assessment.id, assessment.updated, worklist, disabled]);

  function select(id: string, checked: boolean) {
    setSelected((prior) => checked ? [...prior, id] : prior.filter((item) => item !== id));
    setPreview(null); setNotice("");
  }
  async function readCurrent() {
    const [response, freshWorklist] = await Promise.all([
      invoke<{ assessments: SecurityAssessment[] }>("backend_security_workspace", {
        action: "list", assessmentId: null, findingId: null, payload: null,
      }),
      invoke<SecurityRemediationWorklist>("backend_security_workspace", {
        action: "remediation_worklist", assessmentId: assessment.id, findingId: null, payload: null,
      }),
    ]);
    const current = response.assessments?.find((item) => item.id === assessment.id);
    if (!current) throw new Error("The saved assessment is no longer available.");
    const expected = guardianWorklistActionDraft(assessment, worklist, selected);
    const actual = guardianWorklistActionDraft(current, freshWorklist, selected);
    if (actual.revision !== expected.revision || actual.text !== expected.text) {
      throw new Error("The saved assessment changed. Refresh and review it again.");
    }
    return actual;
  }
  async function review(stage: boolean) {
    if (disabled || busy || !selected.length || (stage && !preview)) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("");
    try {
      const current = await readCurrent();
      if (ticket !== generation.current || live.current.disabled || live.current.assessment.id !== assessment.id ||
          live.current.assessment.updated !== assessment.updated || live.current.worklist !== worklist) return;
      if (stage) {
        if (!preview || current.revision !== preview.revision || current.text !== preview.text) {
          throw new Error("The reviewed draft changed. Preview it again.");
        }
        if (onStage(current.text)) {
          setPreview(null); setSelected([]); setNotice("Draft placed in the Task Queue editor. Nothing was queued.");
        }
      } else {
        setPreview(current); setNotice("Review the exact metadata-only draft before staging it.");
      }
    } catch {
      if (ticket === generation.current) { setPreview(null); setNotice("The saved assessment or worklist changed or could not be checked. Refresh and review again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section className="candidate" aria-label="Prepare selected remediation review">
    <h5>Prepare a review for selected findings</h5>
    <p className="muted">Select up to ten saved findings. The draft includes IDs, severity, state, recorded next action and due date only. Staging does not queue or execute anything.</p>
    <ul>{worklist.items.map((item) => <li key={item.finding_id}><label>
      <input type="checkbox" checked={selected.includes(item.finding_id)}
        disabled={disabled || busy || (selected.length >= 10 && !selected.includes(item.finding_id))}
        onChange={(event) => select(item.finding_id, event.target.checked)} />
      {item.severity} · {item.state} · {item.finding_id}
      {item.due_date ? ` · due ${item.due_date}` : " · no due date"}
    </label></li>)}</ul>
    <button type="button" disabled={disabled || busy || !selected.length} onClick={() => void review(false)}>Preview selected review draft</button>
    {preview && <><label>Exact draft<textarea className="document-preview" readOnly rows={8} value={preview.text} /></label>
      <button type="button" disabled={disabled || busy} onClick={() => void review(true)}>Stage reviewed draft</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
