import { useEffect, useState } from "react";
import type { RecoveredScreenDraft } from "./screen-recovered-draft";
import { prepareRecoveredScreenChat, recoveredScreenChatReviewMatches, type RecoveredScreenChatReview } from "./screen-recovered-chat";

export default function ScreenRecoveredChatReview({ draft, disabled, onChat }: {
  draft: RecoveredScreenDraft; disabled: boolean; onChat: (review: RecoveredScreenChatReview) => boolean;
}) {
  const [review, setReview] = useState<RecoveredScreenChatReview | null>(null);
  const [consent, setConsent] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => { setReview(null); setConsent(false); setNotice(""); }, [draft.revision, draft.checkpointSha256, draft.text]);
  const current = review && recoveredScreenChatReviewMatches(review, draft) ? review : null;
  function preview() {
    try { setReview(prepareRecoveredScreenChat(draft)); setConsent(false); setNotice(""); }
    catch (error) { setReview(null); setConsent(false); setNotice(error instanceof Error ? error.message : "Chat preview unavailable."); }
  }
  function stage() {
    if (disabled || !current || !consent || !recoveredScreenChatReviewMatches(current, draft)) return;
    if (onChat(current)) {
      setReview(null); setConsent(false); setNotice("Reviewed text added to an unsent Chat draft. Nothing was sent.");
    }
  }
  return <section aria-label="Review recovered text for Chat">
    <button type="button" disabled={disabled || !draft.text.trim()} onClick={preview}>Preview recovered Chat block</button>
    {current && <section aria-label="Exact recovered Chat block">
      <label>Exact Chat block<textarea className="document-preview" readOnly value={current.block} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={consent} disabled={disabled} onChange={event => setConsent(event.target.checked)} /> I reviewed this exact text for accuracy and private details.</label>
      <button type="button" disabled={disabled || !consent} onClick={stage}>Open reviewed recovery in Chat</button>
      <button type="button" disabled={disabled} onClick={() => { setReview(null); setConsent(false); }}>Discard Chat preview</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
