import { useState } from "react";
import { meetingFollowUpReviewKey, meetingFollowUpStudioDraft, prepareMeetingFollowUp } from "./meeting-follow-up";
import type { MinuteItem } from "./meeting-minutes";

export function MeetingFollowUpReview({ title, items, source, current, onStage }: {
  title: string; items: MinuteItem[]; source: string; current: string;
  onStage: (draft: string, title: string) => boolean;
}) {
  const [review, setReview] = useState<{ signature: string; text: string }>();
  const [confirmed, setConfirmed] = useState(false);
  const [notice, setNotice] = useState("");
  const signature = meetingFollowUpReviewKey(title, items, source, current);
  const fresh = review?.signature === signature && source === current;
  function prepare() {
    if (review && !window.confirm("Replace the current unsent follow-up edits with a new draft?")) return;
    try {
      const text = prepareMeetingFollowUp(title, items, source, current);
      setReview({ signature, text }); setConfirmed(false);
      setNotice("Review the unaddressed draft and edit it before staging.");
    } catch (error) { setNotice(String(error)); }
  }
  function stage() {
    if (!review || !fresh || !confirmed) return;
    try {
      const content = meetingFollowUpStudioDraft(review.text);
      const staged = onStage(content, "Meeting follow-up draft");
      setNotice(staged ? "Unsent follow-up staged in Studio. No email was sent." : "Studio staging cancelled. The draft remains here.");
    } catch (error) { setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Local meeting follow-up">
    <h3>Prepare an unsent follow-up</h3>
    <p>Use only checked minutes items to prepare an editable, unaddressed draft locally. No provider or email service is contacted.</p>
    <button type="button" disabled={source !== current || !items.some(item => item.reviewed)} onClick={prepare}>
      {review ? "Regenerate follow-up" : "Prepare follow-up draft"}
    </button>
    {review && <>
      {!fresh && <p role="alert">The minutes or transcript changed. Regenerate the follow-up before staging.</p>}
      <label>Editable follow-up<textarea rows={12} maxLength={24_000} value={review.text} disabled={!fresh}
        onChange={event => { setReview({ ...review, text: event.target.value }); setConfirmed(false); setNotice(""); }} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={!fresh}
        onChange={event => setConfirmed(event.target.checked)} /> I reviewed the exact follow-up text</label>
      <button type="button" disabled={!fresh || !confirmed || !review.text.trim()} onClick={stage}>Stage unsent follow-up in Studio</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
