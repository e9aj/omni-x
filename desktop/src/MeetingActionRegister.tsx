import { useState } from "react";
import { MeetingActionsBrainRestore } from "./MeetingActionsBrainRestore";
import { MeetingActionsFileRestore } from "./MeetingActionsFileRestore";
import { MeetingFollowUpPlan } from "./MeetingFollowUpPlan";
import { useMeetingJsonSave } from "./meeting-json-save";
import { buildMeetingActionExport, meetingActionExportSignature, extractMeetingActionRegister, meetingActionTaskDraft, previewMeetingActionReconciliation, renderMeetingActionRegister,
  reviewedMeetingActions, validMeetingAction, type MeetingAction } from "./meeting-action-register";

export function MeetingActionRegister({ transcript, onTask, onStudio }: {
  transcript: string; onTask: (draft: string) => void; onStudio: (draft: string) => void;
}) {
  const [source, setSource] = useState("");
  const [items, setItems] = useState<MeetingAction[]>([]);
  const [omitted, setOmitted] = useState(0);
  const [notice, setNotice] = useState("");
  const [exportReview, setExportReview] = useState<{ signature: string; json: string }>();
  const [exportConfirmed, setExportConfirmed] = useState(false);
  const { saving, save } = useMeetingJsonSave();
  const [reconciliation, setReconciliation] = useState<{
    previous: string; current: string; result: ReturnType<typeof previewMeetingActionReconciliation>; edits: string;
  }>();
  const current = source === transcript;
  function extract() {
    if (source && !window.confirm("Replace the current action review and its edits with a fresh extraction?")) return;
    try {
      const result = extractMeetingActionRegister(transcript);
      setSource(transcript); setItems(result.items); setOmitted(result.omitted);
      setReconciliation(undefined);
      setNotice(result.items.length ? "Review each action and its source line. Nothing has been sent or saved." : "No supported explicitly labelled actions were found.");
    } catch { setNotice("The transcript exceeds the local review limit."); }
  }
  function previewReconciliation() {
    try {
      const result = previewMeetingActionReconciliation(items, source, transcript);
      setReconciliation({ previous: source, current: transcript, result, edits: JSON.stringify(items) });
      setNotice("Review the proposed carry-forward before applying it.");
    } catch { setReconciliation(undefined); setNotice("The transcript exceeds the local review limit."); }
  }
  function reconcile() {
    try {
      if (!reconciliation || reconciliation.previous !== source || reconciliation.current !== transcript ||
          reconciliation.edits !== JSON.stringify(items)) throw new Error("Stale review.");
      const result = previewMeetingActionReconciliation(items, source, transcript);
      if (JSON.stringify(result) !== JSON.stringify(reconciliation.result)) throw new Error("Stale review.");
      setSource(transcript); setItems(result.items); setOmitted(result.omitted); setReconciliation(undefined);
      setNotice(`Retained ${result.retained} reviewed actions. ${result.reset} previous reviews need checking again.`);
    } catch { setReconciliation(undefined); setNotice("The transcript or action review changed. Preview reconciliation again."); }
  }
  function edit(index: number, patch: Partial<MeetingAction>) {
    setItems((existing) => existing.map((item, position) => position === index ? { ...item, ...patch, reviewed: false } : item));
    setReconciliation(undefined);
    setNotice("Edited actions require another review.");
  }
  function restore(restored: MeetingAction[]): boolean {
    if (source && !window.confirm("Replace the current unsaved action review with the saved register? Existing Brain notes remain unchanged.")) return false;
    setSource(transcript); setItems(restored.map(item => ({ ...item, reviewed: false })));
    setOmitted(0); setReconciliation(undefined);
    setNotice("Saved actions restored. Compare each current source line and review every action again.");
    return true;
  }
  function task(item: MeetingAction) {
    try { reviewedMeetingActions([item], source, transcript); onTask(meetingActionTaskDraft(item)); }
    catch { setNotice("Review the current action before preparing a task draft."); }
  }
  function studio() {
    try { onStudio(renderMeetingActionRegister(reviewedMeetingActions(items, source, transcript))); }
    catch { setNotice("Review valid actions from the current transcript first."); }
  }
  const reviewed = items.filter((item) => item.reviewed);
  const exportSignature = meetingActionExportSignature(items, source, transcript);
  const exportCurrent = !!exportReview && exportReview.signature === exportSignature;
  function previewExport() {
    try {
      const json = buildMeetingActionExport(items, source, transcript);
      setExportReview({ signature: exportSignature, json }); setExportConfirmed(false);
      setNotice("Review the exact action JSON before saving.");
    } catch (error) { setExportReview(undefined); setExportConfirmed(false); setNotice(String(error)); }
  }
  async function downloadExport() {
    if (saving || !exportReview || !exportCurrent || !exportConfirmed) return;
    try {
      const exact = buildMeetingActionExport(items, source, transcript);
      if (exact !== exportReview.json) throw new Error("The action review changed. Preview it again.");
      const saved = await save(exact);
      if (saved === undefined) return;
      if (saved) setExportReview(undefined);
      setExportConfirmed(false);
      setNotice(saved ? "Reviewed actions saved as a new local file. No task was created." : "Save cancelled. No file was created.");
    } catch { setExportConfirmed(false); setNotice("Save could not be confirmed. Check the selected destination before retrying."); }
  }
  return <section className="candidate" aria-label="Local meeting action register">
    <h3>Review a local action register</h3>
    <p>Recognises explicit Action lines or bullets under Actions. Optional metadata uses “| Owner: name | Due: YYYY-MM-DD”. Missing details remain unspecified. No inference or provider request occurs.</p>
    <button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={extract}>{source ? "Start fresh action extraction" : "Extract structured actions locally"}</button>
    <MeetingActionsBrainRestore transcript={transcript} onRestore={restore} />
    <MeetingActionsFileRestore transcript={transcript} onRestore={restore} />
    {source && !current && <p role="alert">The transcript changed. Preview reconciliation to retain unambiguous unchanged reviews, or start fresh.
      {" "}<button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={previewReconciliation}>Preview action reconciliation</button></p>}
    {reconciliation && !current && reconciliation.previous === source && reconciliation.current === transcript &&
      reconciliation.edits === JSON.stringify(items) && <section className="candidate" aria-label="Action reconciliation preview">
        <h4>Action reconciliation preview</h4>
        <p>{reconciliation.result.retained} reviewed actions can carry forward. {reconciliation.result.reset} previous reviews require fresh checking. Repeated or omitted lines cannot carry reviews.</p>
        {reconciliation.result.discarded.length > 0 && <><p>These previous edits will be discarded:</p><ul>
          {reconciliation.result.discarded.map((item, index) => <li key={index}>Line {item.line} · {item.action} · owner {item.owner || "Unspecified"} · due {item.due || "Unspecified"}</li>)}
        </ul></>}
        <button type="button" onClick={reconcile}>Apply reviewed action reconciliation</button>
        {" "}<button type="button" onClick={() => setReconciliation(undefined)}>Keep previous action review</button>
      </section>}
    {omitted > 0 && <p role="alert">{omitted} actions exceeded the local limits and were omitted.</p>}
    {items.map((item, index) => <article className="candidate" key={item.line}>
      <h4>Action from line {item.line}</h4>
      <p>Source: <q>{item.source}</q></p>
      <label>Action<input maxLength={500} disabled={!current} value={item.action} onChange={(event) => edit(index, { action: event.target.value })} /></label>
      <label>Owner, if stated<input maxLength={100} disabled={!current} value={item.owner} onChange={(event) => edit(index, { owner: event.target.value })} /></label>
      <label>Due date, if stated<input maxLength={10} disabled={!current} placeholder="YYYY-MM-DD" value={item.due} onChange={(event) => edit(index, { due: event.target.value })} /></label>
      {!validMeetingAction(item) && <p role="alert">Enter a valid action and an optional real date in YYYY-MM-DD format.</p>}
      <label className="checkbox-row"><input type="checkbox" checked={item.reviewed} disabled={!current || !validMeetingAction(item)}
        onChange={(event) => setItems((existing) => existing.map((entry, position) => position === index ? { ...entry, reviewed: event.target.checked } : entry))} />
        I reviewed this action and its owner and date</label>
      <button type="button" disabled={!current || !item.reviewed || !validMeetingAction(item)} onClick={() => task(item)}>Prepare unsent task draft</button>
    </article>)}
    {items.length > 0 && <MeetingFollowUpPlan items={items} source={source} transcript={transcript} onStudio={onStudio} />}
    {items.length > 0 && <button type="button" disabled={!current || !reviewed.length || reviewed.some((item) => !validMeetingAction(item))} onClick={studio}>
      Stage reviewed actions in Studio
    </button>}
    {items.length > 0 && <section className="candidate" aria-label="Export reviewed meeting actions">
      <h4>Export reviewed actions</h4>
      <p>Save a new local JSON file containing only checked actions, owners, dates and source line numbers. The transcript and unchecked actions are excluded. Names and action text may be sensitive.</p>
      <button type="button" disabled={saving || !current || !reviewed.length} onClick={previewExport}>Preview action JSON</button>
      {exportReview && !exportCurrent && <p role="alert">The transcript or review changed. Preview the export again.</p>}
      {exportReview && exportCurrent && <>
        <label>Exact JSON to save<textarea readOnly className="document-preview" rows={10} value={exportReview.json} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={exportConfirmed} onChange={event => setExportConfirmed(event.target.checked)} /> I reviewed the exact JSON and its included personal information</label>
        <button type="button" disabled={saving || !exportConfirmed} onClick={() => void downloadExport()}>Save reviewed action JSON as a new file</button>
      </>}
      {exportReview && <button type="button" disabled={saving} onClick={() => { setExportReview(undefined); setExportConfirmed(false); }}>Discard export preview</button>}
    </section>}
    <p role="status">{notice}</p>
  </section>;
}
