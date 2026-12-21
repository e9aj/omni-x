import { useState } from "react";
import { extractMeetingMinutes, previewMeetingMinutesReconciliation, renderReviewedMeetingMinutes, type MinuteItem } from "./meeting-minutes";
import { MeetingFollowUpReview } from "./MeetingFollowUpReview";
import { MeetingMinutesBrainRestore } from "./MeetingMinutesBrainRestore";
import { MeetingMinutesFileReview } from "./MeetingMinutesFileReview";
import { meetingMinutePage } from "./meeting-minute-page";

export function MeetingMinutesReview({ transcript, onStage }: { transcript: string; onStage: (draft: string, title: string) => boolean }) {
  const [title, setTitle] = useState("Meeting minutes");
  const [source, setSource] = useState("");
  const [items, setItems] = useState<MinuteItem[]>([]);
  const [omitted, setOmitted] = useState(0);
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState<string>();
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const visible = meetingMinutePage(items, query, page);
  const [reconciliation, setReconciliation] = useState<{
    previous: string; current: string; result: ReturnType<typeof previewMeetingMinutesReconciliation>;
  }>();
  const current = source === transcript;
  function extract() {
    try {
      const result = extractMeetingMinutes(transcript);
      setSource(transcript); setItems(result.items); setOmitted(result.omitted); setPreview(undefined); setReconciliation(undefined);
      setQuery(""); setPage(0);
      setNotice(result.items.length ? "Review the explicit lines. Only checked items enter the draft." : "No supported labelled lines were found.");
    } catch { setNotice("The transcript exceeds the local review limit."); }
  }
  function previewReconciliation() {
    try {
      const result = previewMeetingMinutesReconciliation(items, source, transcript);
      setReconciliation({ previous: source, current: transcript, result });
      setNotice("Review which edits can carry forward before applying the reconciliation.");
    } catch { setReconciliation(undefined); setNotice("The transcript exceeds the local review limit."); }
  }
  function reconcile() {
    try {
      if (!reconciliation || reconciliation.previous !== source || reconciliation.current !== transcript) throw new Error("Stale reconciliation.");
      const result = previewMeetingMinutesReconciliation(items, source, transcript);
      if (JSON.stringify(result) !== JSON.stringify(reconciliation.result)) throw new Error("Stale reconciliation.");
      setSource(transcript); setItems(result.items); setOmitted(result.omitted); setPreview(undefined);
      setReconciliation(undefined);
      setNotice(`Retained ${result.retained} reviewed unchanged items. ${result.reset} previous reviews need checking again. Preview the new draft before staging.`);
    } catch { setReconciliation(undefined); setNotice("The transcript or review changed. Preview reconciliation again."); }
  }
  function update(index: number, patch: Partial<MinuteItem>) {
    setItems((existing) => existing.map((item, position) => position === index ? { ...item, ...patch } : item));
    setPreview(undefined); setReconciliation(undefined); setNotice("");
  }
  function restore(title: string, restored: MinuteItem[]): boolean {
    if (source && !window.confirm("Replace the current unsaved minutes review with the saved snapshot? Existing Brain notes remain unchanged.")) return false;
    setTitle(title); setSource(transcript); setItems(restored.map((item) => ({ ...item, reviewed: false })));
    setOmitted(0); setPreview(undefined); setReconciliation(undefined);
    setQuery(""); setPage(0);
    setNotice("Saved minutes restored. Check each item against the current transcript before including it.");
    return true;
  }
  function prepare() {
    try { setPreview(renderReviewedMeetingMinutes(title, items, source, transcript)); setNotice("Review the exact minutes draft below."); }
    catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  function stage() {
    try {
      const exact = renderReviewedMeetingMinutes(title, items, source, transcript);
      if (!preview || preview !== exact) throw new Error("The review changed. Preview the minutes again.");
      const staged = onStage(exact, title.trim());
      setNotice(staged ? "The minutes were staged in Studio as an unsaved draft. No note or task was created." : "Studio staging cancelled. The minutes remain here.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Local meeting minutes review">
    <h3>Prepare reviewed meeting minutes</h3>
    <p>Find explicit Decision, Action and Open question lines or bullets under their headings. No inference or provider request is used.</p>
    <button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={extract}>{source ? "Start a fresh extraction" : "Extract local minutes items"}</button>
    <MeetingMinutesBrainRestore transcript={transcript} onRestore={restore} />
    <MeetingMinutesFileReview title={title} items={items} source={source} transcript={transcript} onRestore={restore} />
    {source && !current && <p role="alert">The transcript changed. Review the effect on existing edits before reconciling, or start a fresh extraction.
      {" "}<button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={previewReconciliation}>Preview reconciliation</button></p>}
    {reconciliation && reconciliation.previous === source && reconciliation.current === transcript && !current &&
      <section className="candidate" aria-label="Reconciliation preview">
        <h4>Reconciliation preview</h4>
        <p>{reconciliation.result.retained} reviewed items can carry forward. {reconciliation.result.reset} previous reviews cannot carry forward. Changed, repeated or omitted lines require fresh review.</p>
        {reconciliation.result.needsReview.length > 0 && <><p>These previous reviewed edits will be discarded if you apply:</p>
          <ul>{reconciliation.result.needsReview.map((item, index) => <li key={index}>Line {item.line} · {item.kind}: <q>{item.text}</q></li>)}</ul></>}
        <button type="button" onClick={reconcile}>Apply reviewed reconciliation</button>
        {" "}<button type="button" onClick={() => setReconciliation(undefined)}>Keep previous review</button>
      </section>}
    {omitted > 0 && <p role="alert">{omitted} items exceeded the local limits.</p>}
    {items.length > 0 && <>
      <label>Minutes title<input value={title} maxLength={100} onChange={(event) => { setTitle(event.target.value); setPreview(undefined); }} /></label>
      <label>Search minutes items<input value={query} onChange={event => { setQuery(event.target.value); setPage(0); }} /></label>
      <p role="status">{visible.total} matching items. Reviewed items on every page remain in the minutes preview.</p>
      {visible.rows.map(({ item, index }) => <article className="candidate" key={item.line}>
        <strong>{item.kind} · transcript line {item.line}</strong><p>Source: <q>{item.source}</q></p>
        <label>Reviewed text<input maxLength={500} value={item.text} disabled={!current} onChange={(event) => update(index, { text: event.target.value, reviewed: false })} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={item.reviewed} disabled={!current || !item.text.trim()}
          onChange={(event) => update(index, { reviewed: event.target.checked })} /> Include this reviewed item</label>
      </article>)}
      {visible.pages > 1 && <nav aria-label="Meeting minutes pages">
        <button type="button" disabled={visible.page === 0} onClick={() => setPage(visible.page - 1)}>Previous page</button>
        <span> Page {visible.page + 1} of {visible.pages} </span>
        <button type="button" disabled={visible.page + 1 >= visible.pages} onClick={() => setPage(visible.page + 1)}>Next page</button>
      </nav>}
      <button type="button" disabled={!current || !items.some((item) => item.reviewed)} onClick={prepare}>Preview reviewed minutes</button>
      {preview && current && <><label>Exact unsaved minutes draft<textarea className="document-preview" readOnly rows={12} value={preview} /></label>
        <button type="button" onClick={stage}>Stage minutes in Studio</button></>}
      <MeetingFollowUpReview title={title} items={items} source={source} current={transcript} onStage={onStage} />
    </>}
    <p role="status">{notice}</p>
  </section>;
}
