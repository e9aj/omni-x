import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { REPORT_FIELDS, selectedGuardianReport, selectedGuardianReportStillCurrent, type ReportField, type SelectedReport } from "./guardian-selected-report";
import { GUARDIAN_REPORT_JOURNAL_EVENT, guardianReportPath, saveGuardianReportToBrain } from "./guardian-brain-report";

const FIELD_LABELS: Record<ReportField, string> = {
  title: "Finding titles",
  guidance: "Summaries and recommendations",
  target: "Targets",
  plan: "Remediation owners, dates and plans",
  decisions: "Retest outcomes and risk review dates (metadata only)",
};

export function GuardianSelectedReport({ assessment, disabled }: { assessment: SecurityAssessment; disabled: boolean }) {
  const [ids, setIds] = useState<string[]>([]);
  const [fields, setFields] = useState<ReportField[]>([]);
  const [page, setPage] = useState(0);
  const [preview, setPreview] = useState<SelectedReport>();
  const [acknowledged, setAcknowledged] = useState(false);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [brainPath, setBrainPath] = useState("");
  const [reviewedPath, setReviewedPath] = useState("");
  const [brainAcknowledged, setBrainAcknowledged] = useState(false);
  const mounted = useRef(true);
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  async function current(): Promise<unknown> {
    const response = await invoke<{ assessments: unknown[] }>("backend_security_workspace", {
      action: "list", assessmentId: null, findingId: null, payload: null,
    });
    if (!Array.isArray(response?.assessments)) throw new Error("Saved assessments could not be read.");
    const selected = response.assessments.find((item) => item && typeof item === "object" && "id" in item && item.id === assessment.id);
    if (!selected) throw new Error("The saved assessment is no longer available.");
    return selected;
  }
  function reset() {
    setPreview(undefined); setAcknowledged(false); setNotice(""); setReviewedPath(""); setBrainAcknowledged(false);
  }
  function toggleFinding(id: string) {
    reset();
    setIds((previous) => previous.includes(id) ? previous.filter((item) => item !== id) : previous.length < 20 ? [...previous, id] : previous);
  }
  function toggleField(field: ReportField) {
    reset();
    setFields((previous) => previous.includes(field) ? previous.filter((item) => item !== field) : [...previous, field]);
  }
  async function review() {
    if (disabled || busy || !ids.length) return;
    setBusy(true); reset();
    try {
      const saved = await current();
      if (!mounted.current || disabledRef.current) return;
      const result = selectedGuardianReport(saved, ids, fields);
      if (result.updated !== assessment.updated) {
        setNotice("The saved assessment changed. Refresh assessment records and select findings again."); return;
      }
      setPreview(result);
      setNotice("Review the exact text and optional disclosures before downloading.");
    } catch {
      if (mounted.current) setNotice("The selected saved records could not be validated. Refresh and review again.");
    } finally { if (mounted.current) setBusy(false); }
  }
  async function download() {
    if (disabled || busy || !preview || !acknowledged) return;
    setBusy(true); setNotice("");
    try {
      const saved = await current();
      if (!mounted.current || disabledRef.current) return;
      if (!selectedGuardianReportStillCurrent(preview, saved)) {
        setPreview(undefined); setAcknowledged(false);
        setNotice("Saved records changed. Refresh assessment records and review a new report."); return;
      }
      const url = URL.createObjectURL(new Blob([preview.text], { type: "text/markdown;charset=utf-8" }));
      try {
        const anchor = document.createElement("a");
        anchor.href = url; anchor.download = `omnix-selected-findings-${preview.assessmentId.slice(0, 8)}.md`; anchor.click();
      } finally { URL.revokeObjectURL(url); }
      setNotice("Downloaded the reviewed selected-findings report.");
    } catch {
      if (mounted.current) { setPreview(undefined); setAcknowledged(false); setNotice("The report could not be revalidated or downloaded. Review again."); }
    } finally { if (mounted.current) setBusy(false); }
  }
  async function saveToBrain() {
    if (disabled || busy || !preview || !reviewedPath || !brainAcknowledged) return;
    setBusy(true); setNotice("");
    try {
      await saveGuardianReportToBrain({
        report: preview, path: reviewedPath, store: localStorage, assessment: current,
        read: (path) => invoke("backend_brain_note", { path }),
        create: (path, content) => invoke("backend_brain_create", { path, content }),
        isCurrent: () => mounted.current && !disabledRef.current,
      });
      if (mounted.current) setNotice("Created and verified the reviewed local Brain note.");
    } catch {
      if (mounted.current) setNotice("The report could not be confirmed. Check local report recovery before retrying. No existing note was overwritten.");
    } finally {
      window.dispatchEvent(new Event(GUARDIAN_REPORT_JOURNAL_EVENT));
      if (mounted.current) { setBusy(false); setReviewedPath(""); setBrainAcknowledged(false); }
    }
  }
  const pageSize = 20;
  const pageCount = Math.max(1, Math.ceil(assessment.findings.length / pageSize));
  return <section className="candidate" aria-label="Export selected Guardian findings">
    <h4>Selected findings · Markdown report</h4>
    <p>Choose up to 20 saved findings and the fields to disclose. By default only identifiers, severity and state are included. Optional text may contain sensitive details; pattern redaction cannot detect every secret. Decision metadata excludes rationale, observations and references. No scanner or external request runs.</p>
    {assessment.findings.length === 0 ? <p>No saved findings are available.</p> : <>
      <fieldset disabled={disabled || busy}>
        <legend>Saved findings · {ids.length} selected</legend>
        {assessment.findings.slice(page * pageSize, (page + 1) * pageSize).map((finding) => <label key={finding.id}>
          <input type="checkbox" checked={ids.includes(finding.id)} disabled={ids.length >= 20 && !ids.includes(finding.id)} onChange={() => toggleFinding(finding.id)} />
          {finding.title} · {finding.severity} · {finding.state}
        </label>)}
        <button type="button" disabled={page === 0} onClick={() => setPage((value) => value - 1)}>Previous findings</button>
        <span> Page {page + 1} of {pageCount} </span>
        <button type="button" disabled={page + 1 >= pageCount} onClick={() => setPage((value) => value + 1)}>Next findings</button>
      </fieldset>
      <fieldset disabled={disabled || busy}>
        <legend>Optional fields to disclose</legend>
        {REPORT_FIELDS.map((field) => <label key={field}><input type="checkbox" checked={fields.includes(field)} onChange={() => toggleField(field)} />{FIELD_LABELS[field]}</label>)}
      </fieldset>
      <button type="button" disabled={disabled || busy || !ids.length} onClick={() => void review()}>Preview selected findings report</button>
      {preview && <>
        <label>Exact selected report<textarea className="document-preview" readOnly rows={14} value={preview.text} /></label>
        <label><input type="checkbox" checked={acknowledged} disabled={disabled || busy} onChange={(event) => setAcknowledged(event.target.checked)} />I have reviewed the exact text and its disclosures.</label>
        <button type="button" disabled={disabled || busy || !acknowledged} onClick={() => void download()}>Download reviewed selected report</button>
        <fieldset disabled={disabled || busy}>
          <legend>Create a local Brain note</legend>
          <p>The selected report will be stored as local Markdown. Choose a new relative path using letters, numbers, underscores or hyphens.</p>
          <label>New Brain path<input value={brainPath} placeholder="guardian/review.md" onChange={(event) => {
            setBrainPath(event.target.value); setReviewedPath(""); setBrainAcknowledged(false);
          }} /></label>
          <button type="button" disabled={!brainPath.trim()} onClick={() => {
            try { setReviewedPath(guardianReportPath(brainPath)); setBrainAcknowledged(false); setNotice("Review the exact report and destination before creating."); }
            catch { setReviewedPath(""); setBrainAcknowledged(false); setNotice("Choose a safe relative Markdown path."); }
          }}>Review Brain destination</button>
          {reviewedPath && <>
            <p>Destination: <strong>{reviewedPath}</strong></p>
            <label><input type="checkbox" checked={brainAcknowledged} onChange={(event) => setBrainAcknowledged(event.target.checked)} />I approve creating this exact report at the displayed local destination.</label>
            <button type="button" disabled={!brainAcknowledged} onClick={() => void saveToBrain()}>Create reviewed Brain note</button>
          </>}
        </fieldset>
        <button type="button" disabled={busy} onClick={reset}>Clear report preview</button>
      </>}
    </>}
    <p role="status">{notice}</p>
  </section>;
}
