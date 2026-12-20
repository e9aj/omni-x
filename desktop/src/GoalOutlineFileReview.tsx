import { useEffect, useRef, useState } from "react";
import { buildGoalOutlineFile, parseGoalOutlineFile, previousGoalOutline, GOAL_OUTLINE_FILE_LIMIT, type GoalOutline, type GoalOutlineUndo } from "./goal-outline-file";
import { saveReviewedJson } from "./save-reviewed-json";

export function GoalOutlineFileReview({ objective, criteria, disabled, onStage, onRestore, exportOnly = false }: {
  objective: string; criteria: string; disabled: boolean; onStage: (outline: GoalOutline) => void;
  onRestore?: (objective: string, criteria: string) => void; exportOnly?: boolean;
}) {
  const [preview, setPreview] = useState<{ kind: "export" | "import"; json: string; before: string; value: GoalOutline }>();
  const [confirmed, setConfirmed] = useState(false);
  const [undo, setUndo] = useState<GoalOutlineUndo>();
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const generation = useRef(0);
  useEffect(() => () => { generation.current++; }, []);
  const snapshot = JSON.stringify([objective, criteria]);
  const latest = useRef(snapshot);
  latest.current = snapshot;
  const current = preview?.before === snapshot;
  const reset = () => { generation.current++; setPreview(undefined); setConfirmed(false); };
  function exportPreview() {
    reset();
    try {
      const value = { objective: objective.trim(), criteria: criteria.split(/\r?\n/u).map(item => item.trim()).filter(Boolean) };
      setPreview({ kind: "export", json: buildGoalOutlineFile(value), before: snapshot, value }); setNotice("");
    } catch (error) { setNotice(error instanceof Error ? error.message : "Unable to prepare outline."); }
  }
  async function choose(file?: File) {
    reset(); const token = generation.current; const before = snapshot;
    if (!file) return;
    try {
      if (file.size > GOAL_OUTLINE_FILE_LIMIT) throw new Error("The outline exceeds the local file limit.");
      const json = await file.text();
      const value = parseGoalOutlineFile(json);
      if (generation.current !== token || latest.current !== before) return;
      setPreview({ kind: "import", json, value, before }); setNotice("");
    } catch (error) { if (generation.current === token) setNotice(error instanceof Error ? error.message : "Unable to read outline."); }
  }
  async function save() {
    if (!preview || preview.kind !== "export" || !current || !confirmed || saving) return;
    const token = generation.current;
    setSaving(true); setNotice("");
    try {
      const saved = await saveReviewedJson("goal-outline", preview.json);
      if (generation.current !== token) return;
      reset();
      setNotice(saved ? "Reviewed outline saved to the selected new local file." : "Save cancelled. No file was created.");
    } catch {
      if (generation.current === token) {
        reset(); setNotice("The outline save could not be confirmed. Check the selected location before retrying.");
      }
    } finally { setSaving(false); }
  }
  function stage() {
    if (!preview || preview.kind !== "import" || !current || !confirmed || undo) return;
    setUndo({ before: [objective, criteria], after: [preview.value.objective, preview.value.criteria.join("\n")] });
    onStage(preview.value); reset(); setNotice("Outline staged for editing. Save and start remain separate actions.");
  }
  function restore() {
    const previous = previousGoalOutline(undo, objective, criteria);
    if (!previous || !onRestore) return;
    onRestore(...previous); setUndo(undefined); setNotice("Previous outline text restored. Permission and allowance settings remain unchanged.");
  }
  return <details className="candidate" open={exportOnly || undefined}><summary>{exportOnly ? "Export saved goal outline" : "Transfer a local goal outline"}</summary>
    <p>Files contain the objective and criteria only. They may contain private information. Permissions, budgets, agents and execution history are excluded.</p>
    <fieldset disabled={disabled || saving}><legend>Local outline file</legend>
      <button type="button" onClick={exportPreview}>Preview outline export</button>
      {!exportOnly && <label>Choose an OMNI-X outline JSON file<input type="file" accept=".json,application/json" onChange={event => {
        const file = event.target.files?.[0]; event.target.value = ""; void choose(file);
      }} /></label>}
      {preview && !current && <p role="alert">The outline changed. Prepare the review again.</p>}
      {preview && current && <>
        {preview.kind === "import" && <><label>Current outline<textarea readOnly rows={4} value={objective + "\n\n" + criteria} /></label>
          <p>Selected outline replaces the current unsaved outline and resets priority, allowances and agent selection to defaults. Paid inference remains off.</p></>}
        <label>Exact outline JSON<textarea readOnly rows={8} value={preview.json} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed the full outline and its private information</label>
        {preview.kind === "export" ? <button type="button" disabled={!confirmed || saving} onClick={() => void save()}>{saving ? "Saving reviewed outline…" : "Save reviewed outline"}</button> :
          <button type="button" disabled={!confirmed || Boolean(undo)} onClick={stage}>Stage reviewed outline</button>}
      </>}
      {preview && <button type="button" onClick={reset}>Discard outline review</button>}
      {undo && onRestore && <><label>Previous outline text<textarea readOnly rows={4} value={undo.before[0] + "\n\n" + undo.before[1]} /></label>
        <button type="button" disabled={!previousGoalOutline(undo, objective, criteria)} onClick={restore}>Restore previous outline text</button>
        <button type="button" onClick={() => setUndo(undefined)}>Forget previous outline text</button></>}
    </fieldset>{notice && <p role="status">{notice}</p>}
  </details>;
}
