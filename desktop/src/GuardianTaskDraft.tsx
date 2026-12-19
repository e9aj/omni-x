import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { guardianTaskDraft } from "./guardian-task-draft";
import type { SecurityAssessment, SecurityFinding } from "./security-types";

export function GuardianTaskDraft({ assessment, finding, disabled, onStage }: {
  assessment: SecurityAssessment; finding: SecurityFinding; disabled: boolean; onStage: (text: string) => boolean;
}) {
  const [preview, setPreview] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function readCurrent() {
    const response = await invoke<{ assessments: SecurityAssessment[] }>("backend_security_workspace", {
      action: "list", assessmentId: null, findingId: null, payload: null,
    });
    const current = response.assessments?.find((item) => item.id === assessment.id);
    const selected = current?.findings.find((item) => item.id === finding.id);
    if (!current || !selected) throw new Error("The saved finding is no longer available.");
    return { text: guardianTaskDraft(current, selected), revision: `${current.updated}:${selected.updated}` };
  }
  const revision = `${assessment.updated}:${finding.updated}`;
  async function prepare() {
    if (disabled || busy) return;
    setBusy(true); setPreview(""); setNotice("");
    try {
      const current = await readCurrent();
      if (current.revision !== revision) throw new Error("The saved finding changed. Refresh the assessment first.");
      setPreview(current.text); setNotice("Review this metadata-only draft before placing it in the Task Queue editor.");
    } catch (error) { setNotice(String(error)); } finally { setBusy(false); }
  }
  async function stage() {
    if (disabled || busy || !preview) return;
    setBusy(true);
    try {
      const current = await readCurrent();
      if (current.revision !== revision || current.text !== preview) {
        setPreview(""); setNotice("The saved finding changed. Refresh and review it again."); return;
      }
      if (onStage(current.text)) { setPreview(""); setNotice("Draft placed in the Task Queue editor. Nothing was queued."); }
    } catch (error) { setPreview(""); setNotice(String(error)); } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Prepare defensive review task">
    <button type="button" disabled={disabled || busy} onClick={() => void prepare()}>Preview review task draft</button>
    {preview && <><label>Exact metadata-only task draft<textarea className="document-preview" readOnly rows={8} value={preview} /></label>
      <button type="button" disabled={disabled || busy} onClick={() => void stage()}>Stage reviewed task draft</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
