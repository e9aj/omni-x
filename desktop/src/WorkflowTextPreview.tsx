import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type TextPreview = {
  simulation: true; workflow_run_created: false; provider_calls_sent: false; approvals_requested: false;
  stages: string[][]; outputs: Array<{ id: string; text: string; characters: number; truncated: boolean }>;
};

function isTextPreview(value: unknown): value is TextPreview {
  if (!value || typeof value !== "object") return false;
  const result = value as Partial<TextPreview>;
  return result.simulation === true && result.workflow_run_created === false && result.provider_calls_sent === false &&
    result.approvals_requested === false && Array.isArray(result.stages) &&
    result.stages.every((stage) => Array.isArray(stage) && stage.every((id) => typeof id === "string")) &&
    Array.isArray(result.outputs) && result.outputs.length <= 100 && result.outputs.every((item) =>
      item && typeof item.id === "string" && typeof item.text === "string" && Array.from(item.text).length <= 4000 &&
      Number.isSafeInteger(item.characters) && item.characters >= Array.from(item.text).length && typeof item.truncated === "boolean");
}

export function WorkflowTextPreview({ definition, connected }: { definition: unknown; connected: boolean }) {
  const [report, setReport] = useState<TextPreview>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  async function preview() {
    if (!connected || busy) return;
    setBusy(true); setReport(undefined); setNotice("Checking local text steps…");
    try {
      const value = await invoke<unknown>("backend_workflow_text_preview", { definition });
      if (!isTextPreview(value)) throw new Error("The local preview response was invalid.");
      setReport(value);
      setNotice("Text preview ready. No workflow run, approval or provider request was created.");
    } catch (error) { setNotice(`Text preview unavailable: ${String(error)}`); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Local text workflow dry run">
    <h3>Preview text outputs locally</h3>
    <p>Evaluate the current text-only steps without saving or starting a workflow run. Outputs may contain sensitive input text.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void preview()}>{busy ? "Previewing…" : "Dry run text steps"}</button>
    <p role="status">{notice}</p>
    {report && <ol>{report.outputs.map((output) => <li key={output.id}>
      <strong>{output.id} · {output.characters} characters{output.truncated ? " · first 4,000 shown" : ""}</strong>
      <pre className="document-preview">{output.text || "(empty output)"}</pre>
    </li>)}</ol>}
  </section>;
}
