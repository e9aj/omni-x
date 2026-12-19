import { useState } from "react";
import { extractMeetingMinutes, reconcileMeetingMinutes, renderReviewedMeetingMinutes, type MinuteItem } from "./meeting-minutes";

export function MeetingMinutesReview({ transcript, onStage }: { transcript: string; onStage: (draft: string, title: string) => void }) {
  const [title, setTitle] = useState("Meeting minutes");
  const [source, setSource] = useState("");
  const [items, setItems] = useState<MinuteItem[]>([]);
  const [omitted, setOmitted] = useState(0);
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState<string>();
  const current = source === transcript;
  function extract() {
    try {
      const result = extractMeetingMinutes(transcript);
      setSource(transcript); setItems(result.items); setOmitted(result.omitted); setPreview(undefined);
      setNotice(result.items.length ? "Review the explicit lines. Only checked items enter the draft." : "No supported labelled lines were found.");
    } catch { setNotice("The transcript exceeds the local review limit."); }
  }
  function reconcile() {
    try {
      const result = reconcileMeetingMinutes(items, source, transcript);
      setSource(transcript); setItems(result.items); setOmitted(result.omitted); setPreview(undefined);
      setNotice(`Retained ${result.retained} reviewed unchanged items. ${result.reset} previous reviews need checking again. Preview the new draft before staging.`);
    } catch { setNotice("The transcript exceeds the local review limit."); }
  }
  function update(index: number, patch: Partial<MinuteItem>) {
    setItems((existing) => existing.map((item, position) => position === index ? { ...item, ...patch } : item));
    setPreview(undefined); setNotice("");
  }
  function prepare() {
    try { setPreview(renderReviewedMeetingMinutes(title, items, source, transcript)); setNotice("Review the exact minutes draft below."); }
    catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  function stage() {
    try {
      const exact = renderReviewedMeetingMinutes(title, items, source, transcript);
      if (!preview || preview !== exact) throw new Error("The review changed. Preview the minutes again.");
      onStage(exact, title.trim());
      setNotice("The minutes were offered to Studio as an unsaved draft. No note or task was created.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Local meeting minutes review">
    <h3>Prepare reviewed meeting minutes</h3>
    <p>Find explicit Decision, Action and Open question lines or bullets under their headings. No inference or provider request is used.</p>
    <button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={extract}>{source ? "Start a fresh extraction" : "Extract local minutes items"}</button>
    {source && !current && <p role="alert">The transcript changed. Reconcile unchanged reviewed lines or start a fresh extraction before staging.
      {" "}<button type="button" disabled={!transcript.trim() || transcript.length > 20_000} onClick={reconcile}>Reconcile reviewed lines</button></p>}
    {omitted > 0 && <p role="alert">{omitted} items exceeded the local limits.</p>}
    {items.length > 0 && <>
      <label>Minutes title<input value={title} maxLength={100} onChange={(event) => { setTitle(event.target.value); setPreview(undefined); }} /></label>
      {items.map((item, index) => <article className="candidate" key={item.line}>
        <strong>{item.kind} · transcript line {item.line}</strong><p>Source: <q>{item.source}</q></p>
        <label>Reviewed text<input maxLength={500} value={item.text} disabled={!current} onChange={(event) => update(index, { text: event.target.value, reviewed: false })} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={item.reviewed} disabled={!current || !item.text.trim()}
          onChange={(event) => update(index, { reviewed: event.target.checked })} /> Include this reviewed item</label>
      </article>)}
      <button type="button" disabled={!current || !items.some((item) => item.reviewed)} onClick={prepare}>Preview reviewed minutes</button>
      {preview && current && <><label>Exact unsaved minutes draft<textarea className="document-preview" readOnly rows={12} value={preview} /></label>
        <button type="button" onClick={stage}>Stage minutes in Studio</button></>}
    </>}
    <p role="status">{notice}</p>
  </section>;
}
