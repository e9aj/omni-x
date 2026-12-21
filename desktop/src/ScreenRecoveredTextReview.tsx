import { useRef, useState } from "react";
import type { ScreenTextCheckpoint } from "./screen-text-checkpoint";
import { editRecoveredScreenDraft, newRecoveredScreenDraft, prepareRecoveredScreenHandoff, recoveredScreenHandoffMatches,
  restoreRecoveredScreenDraft, type RecoveredScreenHandoff } from "./screen-recovered-draft";
import type { ScreenTextHistoryReview as HistoryReview } from "./screen-text-history-review";
import ScreenTextExcerpt from "./ScreenTextExcerpt";
import ScreenSelectiveRedaction from "./ScreenSelectiveRedaction";
import ScreenTextHistoryReview from "./ScreenTextHistoryReview";
import ScreenCheckpointComparison from "./ScreenCheckpointComparison";
import ScreenRecoveredCheckpointExport from "./ScreenRecoveredCheckpointExport";
import ScreenRecoveredBrainSave from "./ScreenRecoveredBrainSave";
import ScreenRecoveredChatReview from "./ScreenRecoveredChatReview";
import ScreenLocalCheckpointCompare from "./ScreenLocalCheckpointCompare";
import ScreenRecoveredPrivacyReview from "./ScreenRecoveredPrivacyReview";
import type { RecoveredScreenChatReview } from "./screen-recovered-chat";

export default function ScreenRecoveredTextReview({ checkpoint, revision, currentText, disabled, saveDisabled, chatDisabled, onStage, onClear, onSave, onChat }: {
  checkpoint: ScreenTextCheckpoint; revision: number; currentText: string; disabled: boolean; saveDisabled: boolean;
  chatDisabled: boolean; onChat: (review: RecoveredScreenChatReview) => boolean;
  onStage: (content: string, title: string) => boolean; onClear: () => void;
  onSave: (path: string, content: string, isCurrent: () => boolean) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState(() => newRecoveredScreenDraft(checkpoint, revision));
  const [review, setReview] = useState<RecoveredScreenHandoff | null>(null);
  const [consent, setConsent] = useState(false);
  const [notice, setNotice] = useState("");
  const typing = useRef(false);
  const current = review && recoveredScreenHandoffMatches(review, draft) ? review : null;

  function edit(text: string, manual = false) {
    if (disabled) return;
    try {
      const next = editRecoveredScreenDraft(draft, text, manual, manual && typing.current);
      typing.current = manual;
      setDraft(next); setReview(null); setConsent(false); setNotice("");
    } catch { setNotice("The recovered text could not be changed."); }
  }
  function restore(historyReview: HistoryReview): boolean {
    if (disabled) return false;
    try {
      setDraft(restoreRecoveredScreenDraft(draft, historyReview)); typing.current = false;
      setReview(null); setConsent(false); setNotice("Temporary text revision restored. Review privacy again."); return true;
    } catch { setNotice("The temporary revision changed. Preview it again."); return false; }
  }
  function preview() {
    if (disabled) return;
    try { setReview(prepareRecoveredScreenHandoff(draft)); setConsent(false); setNotice(""); }
    catch (error) { setReview(null); setConsent(false); setNotice(error instanceof Error ? error.message : "Preview unavailable."); }
  }
  function stage() {
    if (disabled || !review || !consent || !recoveredScreenHandoffMatches(review, draft)) return;
    if (onStage(review.payload, "Recovered screenshot text")) {
      setConsent(false); setReview(null); setNotice("Reviewed text opened as an unsaved Studio draft. Nothing was sent or saved.");
    }
  }
  return <section aria-label="Review recovered screenshot text">
    <p className="muted">The recovered text has unverified origin and accuracy. Edit or select passages locally before staging. No image is included. Temporary revisions may retain earlier private text in this view until cleared.</p>
    <label>Review or redact recovered text<textarea className="document-preview" maxLength={20_000} value={draft.text}
      onFocus={() => { typing.current = false; }} onBlur={() => { typing.current = false; }}
      onChange={(event) => edit(event.target.value, true)} /></label>
    <ScreenTextExcerpt source={draft.text} disabled={disabled} onApply={(text) => { typing.current = false; edit(text); }} />
    <ScreenSelectiveRedaction source={draft.text} disabled={disabled} onApply={(text) => { typing.current = false; edit(text); }} />
    <ScreenRecoveredPrivacyReview text={draft.text} revision={revision} checkpointSha256={draft.checkpointSha256}
      disabled={disabled} onApply={(text) => { typing.current = false; edit(text); }} />
    <ScreenTextHistoryReview history={draft.history} revision={revision} text={draft.text} disabled={disabled} onRestore={restore} />
    {draft.history && <button type="button" disabled={disabled} onClick={() => {
      setDraft({ ...draft, history: null }); setReview(null); setConsent(false); setNotice("Temporary edit history cleared from this view.");
    }}>Clear temporary edit history</button>}
    <ScreenRecoveredCheckpointExport draft={draft} disabled={disabled} />
    <ScreenRecoveredBrainSave draft={draft} disabled={disabled || saveDisabled} onSave={onSave} />
    <ScreenRecoveredChatReview draft={draft} disabled={disabled || chatDisabled} onChat={onChat} />
    <button type="button" disabled={disabled || !draft.text.trim()} onClick={preview}>Preview recovered Studio draft</button>
    {current && <section aria-label="Exact recovered Studio draft">
      <label>Exact Studio draft<textarea className="document-preview" readOnly value={current.payload} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={consent} disabled={disabled} onChange={(event) => setConsent(event.target.checked)} /> I reviewed this exact text for accuracy and private details.</label>
      <button type="button" disabled={disabled || !consent} onClick={stage}>Open reviewed recovery in Studio</button>
      <button type="button" disabled={disabled} onClick={() => { setReview(null); setConsent(false); }}>Discard handoff preview</button>
    </section>}
    <ScreenCheckpointComparison baseline={draft.text} current={currentText} disabled={disabled} onStage={onStage}
      onApply={text => { typing.current = false; edit(text); setNotice("Selected current changes applied to this recovered draft only. Earlier text remains in temporary history."); }} />
    <ScreenLocalCheckpointCompare text={draft.text} disabled={disabled} onStage={onStage}
      onApply={text => { typing.current = false; edit(text); setNotice("Selected changes applied to this recovered draft only. The checkpoint files remain unchanged."); }} />
    <button type="button" disabled={disabled} onClick={onClear}>Clear recovered text and temporary revisions</button>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
