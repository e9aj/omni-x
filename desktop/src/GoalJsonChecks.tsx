import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { goalCheckEvidence, requireGoalJsonCheck, type GoalCheckBinding, type GoalCheckInput, type GoalCheckStatus } from "./goal-json-checks";

export function GoalJsonChecks({ binding, onDraft }: { binding: GoalCheckBinding; onDraft: (text: string) => void }) {
  const [inputs, setInputs] = useState<GoalCheckInput[]>([{ pointer: "", expected: "" }, { pointer: "", expected: "" }]);
  const [results, setResults] = useState<GoalCheckStatus[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const draft = results ? goalCheckEvidence(binding, inputs, results) : null;
  function change(index: number, field: keyof GoalCheckInput, value: string) {
    setResults(null); setError("");
    setInputs((items) => items.map((item, i) => i === index ? { ...item, [field]: value } : item));
  }
  async function check() {
    if (busy || inputs.some((item) => !item.expected.trim())) return;
    setBusy(true); setResults(null); setError("");
    try {
      const statuses: GoalCheckStatus[] = [];
      for (const item of inputs) {
        const response = await invoke("backend_goal_result_check", { id: binding.goalId, stepId: binding.stepId,
          jobId: binding.jobId, expectedSha256: binding.digest, pointer: item.pointer, expectedJson: item.expected });
        statuses.push(requireGoalJsonCheck(response, binding));
      }
      setResults(statuses);
    } catch { setError("The checks could not be verified against the same saved result. Reload the result and try again."); }
    finally { setBusy(false); }
  }
  return <fieldset disabled={busy}><legend>Compare multiple saved JSON values</legend>
    <p className="muted">Check up to six values against this exact saved result. Each check is local and read-only.</p>
    {inputs.map((item, index) => <div key={index}>
      <label>JSON pointer {index + 1}<input maxLength={300} placeholder="/status" value={item.pointer} onChange={(event) => change(index, "pointer", event.target.value)} /></label>
      <label>Expected JSON scalar {index + 1}<input maxLength={1000} placeholder={'"ready"'} value={item.expected} onChange={(event) => change(index, "expected", event.target.value)} /></label>
      {results && <p role="status">{results[index] === "matched" ? "Matched" : results[index] === "different" ? "Different" : results[index] === "path_missing" ? "Pointer not found" : "Result is not valid unambiguous JSON"}</p>}
      {inputs.length > 2 && <button type="button" onClick={() => { setResults(null); setInputs((items) => items.filter((_, i) => i !== index)); }}>Remove check {index + 1}</button>}
    </div>)}
    {inputs.length < 6 && <button type="button" onClick={() => { setResults(null); setInputs((items) => [...items, { pointer: "", expected: "" }]); }}>Add check</button>}
    <button type="button" disabled={inputs.some((item) => !item.expected.trim())} onClick={() => void check()}>Check all values</button>
    {error && <p role="alert">{error}</p>}
    {draft && <button type="button" onClick={() => onDraft(draft)}>Copy matched checks to evidence draft</button>}
    {results?.every((status) => status === "matched") && !draft && <p>Use distinct pointers and a shorter evidence summary to copy these checks.</p>}
  </fieldset>;
}
