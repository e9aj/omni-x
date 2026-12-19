import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

export type GoalAutomaticCheckConfig = { criterion_id: string; pointer: string; expected_json: string };

export function GoalAutomaticCheck<T extends { id: string }>({ goalId, index, stepId, criterionId, criterionText, config, editable, onSaved }: {
  goalId: string; index: number; stepId: string; criterionId: string; criterionText: string;
  config?: GoalAutomaticCheckConfig; editable: boolean; onSaved: (goal: T) => void;
}) {
  const [pointer, setPointer] = useState(config?.pointer ?? "/status");
  const [expected, setExpected] = useState(config?.expected_json ?? "");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const requiredCriterion = `JSON result value at ${JSON.stringify(pointer)} equals ${expected.trim()}.`;
  const eligible = expected.trim().length > 0 && criterionText === requiredCriterion;

  async function save(remove: boolean) {
    if (busy || !editable || (!remove && !eligible)) return;
    if (!window.confirm(remove ? "Remove automatic verification for this milestone?" :
      "Allow this milestone to advance automatically when the saved result matches this exact JSON value? This checks result content only. Existing permissions and budgets still apply.")) return;
    setBusy(true); setNotice("");
    try {
      const response = await invoke<{ goal: T; task_id: null; continued: false }>("backend_goal_configure_json_check", {
        id: goalId, stepIndex: index, stepId, criterionId,
        pointer: remove ? null : pointer, expectedJson: remove ? null : expected,
      });
      if (response?.goal?.id !== goalId || response.task_id !== null || response.continued !== false) throw new Error();
      onSaved(response.goal);
      setNotice(remove ? "Automatic verification removed." : "Automatic verification saved. No task was started.");
    } catch { setNotice("The check could not be saved. Reload the goal and verify the milestone and JSON scalar."); }
    finally { setBusy(false); }
  }

  return <fieldset disabled={busy}>
    <legend>Automatic JSON verification</legend>
    <p className="muted">{config ? "An owner-configured check is saved for this milestone." : "Owner evidence review is required by default."} A match checks saved result content only.</p>
    {config && <p>Saved pointer: <code>{config.pointer || "(root)"}</code> · Expected: <code>{config.expected_json}</code></p>}
    {editable && <>
      <label>JSON pointer<input maxLength={300} value={pointer} onChange={(event) => setPointer(event.target.value)} /></label>
      <label>Expected JSON scalar<input maxLength={1000} value={expected} placeholder={'"ready"'} onChange={(event) => setExpected(event.target.value)} /></label>
      {!eligible && expected.trim() && <p className="muted">Automatic checks require this exact content-only criterion. Revise the milestone criterion first. <code>{requiredCriterion}</code></p>}
      <button type="button" disabled={!eligible} onClick={() => void save(false)}>Review and save automatic check</button>
      {config && <button type="button" onClick={() => void save(true)}>Remove automatic check</button>}
    </>}
    {notice && <p role="status">{notice}</p>}
  </fieldset>;
}
