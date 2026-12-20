import { useEffect, useState } from "react";
import { confirmScreenHandoffReview, prepareScreenHandoffReview, type ScreenHandoffDestination, type ScreenHandoffReview as Review } from "./screen-handoff-review";
import { scanScreenSensitiveText } from "./screen-sensitive-scan";
import { SCREEN_SENSITIVE_CATEGORIES } from "./screen-redaction";
import ScreenAccessibleDescription from "./ScreenAccessibleDescription";

export default function ScreenHandoffReview({ text, imageRevision, disabled, chatDisabled, onHandoff, onStageDescription }: {
  text: string; imageRevision: number; disabled: boolean; chatDisabled: boolean; onHandoff: (destination: ScreenHandoffDestination) => void;
  onStageDescription: (content: string, title: string, revision: number) => boolean;
}) {
  const [destination, setDestination] = useState<ScreenHandoffDestination>("studio");
  const [review, setReview] = useState<Review>();
  const [accuracy, setAccuracy] = useState(false);
  const [privacy, setPrivacy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => { setAccuracy(false); setPrivacy(false); }, [text, imageRevision]);
  const current = !!review && confirmScreenHandoffReview(review, text, imageRevision, destination);
  function clear() { setReview(undefined); setAccuracy(false); setPrivacy(false); setNotice(""); }
  function prepare() {
    if (disabled) return;
    try { setReview(prepareScreenHandoffReview(text, imageRevision, destination)); setAccuracy(false); setPrivacy(false); setNotice(""); }
    catch (error) { clear(); setNotice(error instanceof Error ? error.message : "The handoff could not be prepared."); }
  }
  function handoff() {
    if (disabled || (destination === "chat" && chatDisabled) || !review || !accuracy || !privacy ||
        !confirmScreenHandoffReview(review, text, imageRevision, destination)) return;
    onHandoff(destination);
    clear(); setNotice("Local handoff requested. Review the destination before taking further action.");
  }
  const counts = current ? scanScreenSensitiveText(text) : null;
  return <><ScreenAccessibleDescription key={imageRevision} revision={imageRevision} disabled={disabled} onStage={onStageDescription} />
    {text.trim() && <details className="candidate">
    <summary>Review a screenshot text handoff</summary>
    <p className="muted">Inspect the exact text fragment before opening it in Chat or Studio. This action copies no image, sends no request and creates no note.</p>
    <fieldset disabled={disabled}>
      <legend>Local handoff review</legend>
      <label>Destination<select value={destination} onChange={(event) => { setDestination(event.target.value as ScreenHandoffDestination); clear(); }}>
        <option value="studio">Studio draft</option><option value="chat">Unsent Chat draft</option>
      </select></label>
      <button type="button" onClick={prepare}>Prepare handoff preview</button>
      {review && !current && <p role="alert">The screenshot or text changed. Prepare a new preview.</p>}
      {review && current && counts && <>
        <label>Exact {destination === "chat" ? "Chat block" : "Studio draft body"}<textarea className="document-preview" readOnly value={review.payload} /></label>
        <p className="muted">Possible private patterns in the reviewed text are listed below. Other private details may remain. The destination may contain other draft text.</p>
        <ul>{SCREEN_SENSITIVE_CATEGORIES.map((category) => <li key={category}>{category} · {counts[category]} possible matches</li>)}</ul>
        <label className="checkbox-row"><input type="checkbox" checked={accuracy} onChange={(event) => setAccuracy(event.target.checked)} /> I checked the transcription against the screenshot.</label>
        <label className="checkbox-row"><input type="checkbox" checked={privacy} onChange={(event) => setPrivacy(event.target.checked)} /> I checked this text for private details before handoff.</label>
        <button type="button" disabled={!accuracy || !privacy || (destination === "chat" && chatDisabled)} onClick={handoff}>Open reviewed {destination === "chat" ? "Chat" : "Studio"} draft</button>
        <button type="button" onClick={clear}>Discard handoff preview</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>}</>;
}
