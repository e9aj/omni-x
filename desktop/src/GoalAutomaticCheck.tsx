import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { GoalCheckRetryReview } from "./GoalCheckRetryReview";

export type GoalAutomaticCheckConfig = { criterion_id: string; pointer: string; expected_json: string; kind?: "structured_exact_v1" | "numeric_range_v1" | "literal_text_v1" };

function initialExpected(config?: GoalAutomaticCheckConfig): string {
  if (config?.kind !== "literal_text_v1") return config?.expected_json ?? "";
  try { const value: unknown = JSON.parse(config.expected_json); return typeof value === "string" ? value : ""; }
  catch { return ""; }
}

export function GoalAutomaticCheck<T extends { id: string }>({ goalId, index, stepId, criterionId, criterionText, config, editable, onSaved }: {
  goalId: string; index: number; stepId: string; criterionId: string; criterionText: string;
  config?: GoalAutomaticCheckConfig; editable: boolean; onSaved: (goal: T) => void;
}) {
  const [pointer, setPointer] = useState(config?.pointer ?? "/status");
  const [expected, setExpected] = useState(initialExpected(config));
  const [kind, setKind] = useState<"scalar" | "structured_exact_v1" | "numeric_range_v1" | "literal_text_v1">(config?.kind ?? "scalar");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const requiredCriterion = kind === "literal_text_v1"
    ? `Text result contains the literal ${JSON.stringify(expected.trim())}.`
    : kind === "structured_exact_v1"
    ? `JSON result structure at ${JSON.stringify(pointer)} exactly equals ${expected.trim()}.`
    : kind === "numeric_range_v1"
      ? `JSON result number at ${JSON.stringify(pointer)} is within the inclusive range ${expected.trim()}.`
      : `JSON result value at ${JSON.stringify(pointer)} equals ${expected.trim()}.`;
  const literalValid = Array.from(expected.trim()).length >= 8 && Array.from(expected.trim()).length <= 200 &&
    !/[\u0000-\u001f\u007f-\u009f\ud800-\udfff]/u.test(expected.trim());
  const eligible = expected.trim().length > 0 && (kind !== "literal_text_v1" || literalValid) && criterionText === requiredCriterion;

  async function save(remove: boolean) {
    if (busy || !editable || (!remove && !eligible)) return;
    if (!window.confirm(remove ? "Remove automatic verification for this milestone?" :
      "Allow this milestone to advance automatically when the saved result matches this content check? Existing permissions and budgets still apply.")) return;
    setBusy(true); setNotice("");
    try {
      const response = await invoke<{ goal: T; task_id: null; continued: false }>("backend_goal_configure_json_check", {
        id: goalId, stepIndex: index, stepId, criterionId,
        pointer: remove ? null : kind === "literal_text_v1" ? "" : pointer,
        expectedJson: remove ? null : kind === "literal_text_v1" ? JSON.stringify(expected.trim()) : expected,
        kind: remove ? null : kind,
      });
      if (response?.goal?.id !== goalId || response.task_id !== null || response.continued !== false) throw new Error();
      onSaved(response.goal);
      setNotice(remove ? "Automatic verification removed." : "Automatic verification saved. No task was started.");
    } catch { setNotice("The check could not be saved. Reload the goal and verify the milestone and bounded value."); }
    finally { setBusy(false); }
  }

  return <fieldset disabled={busy}>
    <legend>Automatic result verification</legend>
    <p className="muted">{config ? "An owner-configured check is saved for this milestone." : "Owner evidence review is required by default."} A match checks saved result content only.</p>
    {config && (config.kind === "literal_text_v1" ? <p>Saved case-sensitive literal: <code>{config.expected_json}</code></p> :
      <p>Saved {config.kind === "structured_exact_v1" ? "structure" : config.kind === "numeric_range_v1" ? "numeric range" : "scalar"} pointer: <code>{config.pointer || "(root)"}</code> · Expected: <code>{config.expected_json}</code></p>)}
    {editable && <>
      <label>Check type<select value={kind} onChange={(event) => setKind(event.target.value as typeof kind)}>
        <option value="scalar">Exact scalar</option><option value="structured_exact_v1">Exact object or array</option>
        <option value="numeric_range_v1">Inclusive numeric range</option><option value="literal_text_v1">Literal text present</option>
      </select></label>
      {kind !== "literal_text_v1" && <label>JSON pointer<input maxLength={300} value={pointer} onChange={(event) => setPointer(event.target.value)} /></label>}
      <label>{kind === "literal_text_v1" ? "Expected literal text (8–200 characters)" : kind === "structured_exact_v1" ? "Expected complete JSON object or array" : kind === "numeric_range_v1" ? 'Expected range, e.g. {"min":0,"max":1}' : "Expected JSON scalar"}<input maxLength={kind === "literal_text_v1" ? 400 : 1000} value={expected} placeholder={kind === "literal_text_v1" ? "Review complete" : kind === "structured_exact_v1" ? '{"status":"ready"}' : kind === "numeric_range_v1" ? '{"min":0,"max":1}' : '"ready"'} onChange={(event) => setExpected(event.target.value)} /></label>
      {kind === "literal_text_v1" && <p className="muted">The saved result must contain this exact case-sensitive text. Presence alone cannot verify external work or the meaning of the result.</p>}
      {kind === "structured_exact_v1" && <p className="muted">The complete selected structure must match, including all keys and array order. Limits apply to nesting and size. This checks result content only.</p>}
      {kind === "numeric_range_v1" && <p className="muted">The selected JSON value must be a number between the reviewed minimum and maximum, inclusive. Booleans and numeric strings do not match.</p>}
      {!eligible && expected.trim() && <p className="muted">Automatic checks require this exact content-only criterion. Revise the milestone criterion first. <code>{requiredCriterion}</code></p>}
      <button type="button" disabled={!eligible} onClick={() => void save(false)}>Review and save automatic check</button>
      {config && <button type="button" onClick={() => void save(true)}>Remove automatic check</button>}
      {config && <GoalCheckRetryReview goalId={goalId} stepId={stepId} editable={editable && !busy} onSaved={onSaved} />}
    </>}
    {notice && <p role="status">{notice}</p>}
  </fieldset>;
}
