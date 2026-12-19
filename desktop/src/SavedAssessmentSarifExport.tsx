import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { savedAssessmentSarif } from "./security-saved-sarif";

export function SavedAssessmentSarifExport({ assessmentId, disabled }: { assessmentId: string; disabled: boolean }) {
  const [preview, setPreview] = useState<{ assessmentId: string; text: string }>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  async function current() {
    const response = await invoke<{ assessments: unknown[] }>("backend_security_workspace", {
      action: "list", assessmentId: null, findingId: null, payload: null,
    });
    if (!Array.isArray(response?.assessments)) throw new Error("Saved assessments could not be read.");
    const selected = response.assessments.find((item) => item && typeof item === "object" && "id" in item && item.id === assessmentId);
    if (!selected) throw new Error("The selected saved assessment is no longer available.");
    return savedAssessmentSarif(selected);
  }
  async function review() {
    if (disabled || busy) return;
    setBusy(true); setPreview(undefined); setNotice("");
    try { setPreview(await current()); setNotice("Review the exact metadata-only JSON before downloading."); }
    catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  async function download() {
    if (disabled || busy || !preview || preview.assessmentId !== assessmentId) return;
    setBusy(true); setNotice("");
    try {
      const latest = await current();
      if (latest.text !== preview.text) {
        setPreview(latest); setNotice("Saved metadata changed. Review the refreshed preview before downloading."); return;
      }
      const url = URL.createObjectURL(new Blob([preview.text], { type: "application/sarif+json;charset=utf-8" }));
      try {
        const anchor = document.createElement("a");
        anchor.href = url; anchor.download = `omnix-saved-metadata-${preview.assessmentId.slice(0, 8)}.sarif`; anchor.click();
      } finally { URL.revokeObjectURL(url); }
      setNotice("Downloaded the reviewed saved metadata. No scanner was run.");
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Export saved finding metadata as SARIF">
    <h4>Saved finding metadata · SARIF 2.1.0</h4>
    <p>Export finding identifiers, severity and saved state only. Titles, targets, evidence and credentials are excluded. No scanner or external request is started.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void review()}>Preview saved metadata SARIF</button>
    {preview?.assessmentId === assessmentId && <><label>Exact SARIF JSON<textarea className="document-preview" readOnly rows={12} value={preview.text} /></label>
      <button type="button" disabled={disabled || busy} onClick={() => void download()}>Download reviewed SARIF</button>
      <button type="button" disabled={busy} onClick={() => { setPreview(undefined); setNotice("Preview cleared."); }}>Clear SARIF preview</button></>}
    <p role="status">{notice}</p>
  </section>;
}
