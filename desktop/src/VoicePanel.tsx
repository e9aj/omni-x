import { lazy, Suspense, useState, type Dispatch, type SetStateAction } from "react";
import { voiceCapabilityLabels, type VoiceCapabilities, type VoiceInputDevice } from "./voice-capabilities";
import type { MeetingRecordReview, UnconfirmedMeetingRecord } from "./meeting-record";
import type { VoiceTranscriptionReview } from "./voice-transcription-review";

const MeetingMinutesReview = lazy(() => import("./MeetingMinutesReview").then((module) => ({ default: module.MeetingMinutesReview })));
const VoiceTranscriptMergeReview = lazy(() => import("./VoiceTranscriptMergeReview").then((module) => ({ default: module.VoiceTranscriptMergeReview })));
const VoiceTranscriptFileReview = lazy(() => import("./VoiceTranscriptFileReview").then((module) => ({ default: module.VoiceTranscriptFileReview })));
const VoiceTranscriptCorrections = lazy(() => import("./VoiceTranscriptCorrections").then((module) => ({ default: module.VoiceTranscriptCorrections })));
const MeetingActionRegister = lazy(() => import("./MeetingActionRegister").then((module) => ({ default: module.MeetingActionRegister })));

type VoicePanelProps = {
  voiceMeetingTools: typeof import("./voice-meeting-tools") | null;
  voiceMeetingToolsError: boolean;
  setVoiceMeetingToolsRetry: Dispatch<SetStateAction<number>>;
  voiceCapabilities: VoiceCapabilities | undefined;
  status: { connected: boolean };
  modelsError: string | undefined;
  voicePath: string;
  setVoicePath: Dispatch<SetStateAction<string>>;
  voiceModel: string;
  voiceBusy: boolean;
  setVoiceModel: Dispatch<SetStateAction<string>>;
  voiceTranscriptReview: VoiceTranscriptionReview | null;
  transcribeVoice: () => Promise<void>;
  voiceRecordingSession: string | null;
  voiceNotePath: string;
  setVoiceNotePath: Dispatch<SetStateAction<string>>;
  voiceRecordingDuration: number;
  setVoiceRecordingDuration: Dispatch<SetStateAction<number>>;
  recordAndTranscribeVoice: (device?: VoiceInputDevice) => Promise<void>;
  stopVoiceMeetingRecording: () => Promise<void>;
  voiceRecordingNotice: string;
  voiceTranscriptStatus: string;
  voiceText: string;
  voiceMeetingSaving: boolean;
  updateVoiceTranscript: (value: string) => void;
  setVoiceTranscriptStatus: Dispatch<SetStateAction<string>>;
  setVoiceTranscriptReview: Dispatch<SetStateAction<VoiceTranscriptionReview | null>>;
  voiceMeetingTitle: string;
  setVoiceMeetingTitle: Dispatch<SetStateAction<string>>;
  useVoiceTranscriptInChat: () => void;
  prepareMeetingPrompt: (intent: "summary" | "decisions-actions" | "follow-up") => void;
  stageReviewedLocalDraft: (content: string, title?: string) => boolean;
  prepareReviewedMeetingActionDraft: (draft: string) => void;
  reviewMeetingActions: () => void;
  voiceActions: string[];
  setVoiceActions: Dispatch<SetStateAction<string[]>>;
  setVoiceActionStatus: Dispatch<SetStateAction<string>>;
  prepareMeetingActionTask: (action: string, index: number) => void;
  voiceActionStatus: string;
  reviewMeetingDecisions: () => void;
  voiceDecisions: string[];
  setVoiceDecisions: Dispatch<SetStateAction<string[]>>;
  setVoiceDecisionStatus: Dispatch<SetStateAction<string>>;
  stageMeetingDecisionsInStudio: () => void;
  voiceDecisionStatus: string;
  setVoiceMeetingReview: Dispatch<SetStateAction<MeetingRecordReview | null>>;
  setVoiceMeetingSavedPath: Dispatch<SetStateAction<string>>;
  setVoiceMeetingSaveStatus: Dispatch<SetStateAction<string>>;
  voiceMeetingNotePath: string;
  setVoiceMeetingNotePath: Dispatch<SetStateAction<string>>;
  voiceMeetingUnconfirmed: UnconfirmedMeetingRecord[];
  previewVoiceMeetingRecord: () => void;
  voiceMeetingReview: MeetingRecordReview | null;
  saveVoiceTranscriptToBrain: () => Promise<void>;
  voiceMeetingSaveStatus: string;
  inspectUnconfirmedMeetingRecord: (note: UnconfirmedMeetingRecord) => Promise<void>;
  voiceMeetingSavedPath: string;
  navigateTo: (target: string, label?: string) => void;
  openNote: (path: string, discardConfirmed?: boolean) => Promise<boolean>;
  localSpeechVoice: string;
  localSpeechVoices: SpeechSynthesisVoice[];
  setLocalSpeechVoice: Dispatch<SetStateAction<string>>;
  speakWithLocalWindowsVoice: () => void;
  localSpeechActive: boolean;
  localSpeechStatus: string;
  stopLocalWindowsSpeech: () => void;
  speakVoice: () => Promise<void>;
  recordVoiceNote: () => Promise<void>;
  listVoiceDevices: () => Promise<void>;
  voiceDevices: VoiceInputDevice[];
};

export default function VoicePanel(props: VoicePanelProps) {
  const [inputIndex, setInputIndex] = useState("");
  const [listingInputs, setListingInputs] = useState(false);
  const [inputNotice, setInputNotice] = useState("");
  const {
    voiceMeetingTools,
    voiceMeetingToolsError,
    setVoiceMeetingToolsRetry,
    voiceCapabilities,
    status,
    modelsError,
    voicePath,
    setVoicePath,
    voiceModel,
    voiceBusy,
    setVoiceModel,
    voiceTranscriptReview,
    transcribeVoice,
    voiceRecordingSession,
    voiceNotePath,
    setVoiceNotePath,
    voiceRecordingDuration,
    setVoiceRecordingDuration,
    recordAndTranscribeVoice,
    stopVoiceMeetingRecording,
    voiceRecordingNotice,
    voiceTranscriptStatus,
    voiceText,
    voiceMeetingSaving,
    updateVoiceTranscript,
    setVoiceTranscriptStatus,
    setVoiceTranscriptReview,
    voiceMeetingTitle,
    setVoiceMeetingTitle,
    useVoiceTranscriptInChat,
    prepareMeetingPrompt,
    stageReviewedLocalDraft,
    prepareReviewedMeetingActionDraft,
    reviewMeetingActions,
    voiceActions,
    setVoiceActions,
    setVoiceActionStatus,
    prepareMeetingActionTask,
    voiceActionStatus,
    reviewMeetingDecisions,
    voiceDecisions,
    setVoiceDecisions,
    setVoiceDecisionStatus,
    stageMeetingDecisionsInStudio,
    voiceDecisionStatus,
    setVoiceMeetingReview,
    setVoiceMeetingSavedPath,
    setVoiceMeetingSaveStatus,
    voiceMeetingNotePath,
    setVoiceMeetingNotePath,
    voiceMeetingUnconfirmed,
    previewVoiceMeetingRecord,
    voiceMeetingReview,
    saveVoiceTranscriptToBrain,
    voiceMeetingSaveStatus,
    inspectUnconfirmedMeetingRecord,
    voiceMeetingSavedPath,
    navigateTo,
    openNote,
    localSpeechVoice,
    localSpeechVoices,
    setLocalSpeechVoice,
    speakWithLocalWindowsVoice,
    localSpeechActive,
    localSpeechStatus,
    stopLocalWindowsSpeech,
    speakVoice,
    recordVoiceNote,
    listVoiceDevices,
    voiceDevices
  } = props;
  const selectedInput = voiceDevices.find(device => String(device.index) === inputIndex);
  return (
          <section className="panel panel-voice">
            <p className="eyebrow">Local voice</p>
            <h2>Voice</h2>
            {!voiceMeetingTools && <p role="status">{voiceMeetingToolsError ? "Meeting tools could not be loaded." : "Loading local meeting tools…"} {voiceMeetingToolsError && <button type="button" onClick={() => setVoiceMeetingToolsRetry((value) => value + 1)}>Retry loading meeting tools</button>}</p>}
            <p className="muted">
              OMNI-X only uses locally installed engines after explicit
              microphone or audio-output permission. No remote audio upload is
              enabled.
            </p>
            {voiceCapabilities ? (
              <div className="capability-list">
                {(Object.keys(voiceCapabilityLabels) as Array<keyof VoiceCapabilities>).map((name) => (
                  <article className="candidate" key={name}>
                    <strong>{voiceCapabilityLabels[name]}</strong>
                    <span>{name === "remote_upload" || name === "wake_word" ? (voiceCapabilities[name] ? "available" : "unavailable") : (voiceCapabilities[name] ? "detected" : "not detected")}</span>
                  </article>
                ))}
              </div>
            ) : (
              <p className="muted">{!status.connected ? "Connect the local runtime to check voice capabilities." : modelsError ? "Voice capabilities could not be loaded." : "Checking local capabilities…"}</p>
            )}
            <div className="voice-workbench">
            <section>
            <h3>Offline dictation</h3>
            <p className="muted">Choose a WAV file in the workspace and an existing local Whisper model directory. No model is downloaded.</p>
            <label>WAV file path<input value={voicePath} onChange={(event) => setVoicePath(event.target.value)} placeholder="audio/recording.wav" /></label>
            <label>Local Whisper model directory<input value={voiceModel} disabled={voiceBusy} onChange={(event) => setVoiceModel(event.target.value)} placeholder="C:/local/whisper-model" /></label>
            <button disabled={!status.connected || voiceBusy || !!voiceTranscriptReview || !voiceCapabilities?.local_stt || !voicePath.trim() || !voiceModel.trim()} onClick={() => void transcribeVoice()}>Transcribe locally</button>
            <fieldset disabled={voiceBusy && !voiceRecordingSession}>
              <legend>Local meeting recording</legend>
              <button type="button" disabled={!status.connected || voiceBusy || listingInputs || !voiceCapabilities?.audio_devices}
                onClick={async () => {
                  setInputIndex(""); setListingInputs(true); setInputNotice("");
                  try { await listVoiceDevices(); setInputNotice("Input list refreshed. Choose an input or use the operating system default."); }
                  catch { setInputNotice("Input devices could not be listed. Check local audio permission and availability."); }
                  finally { setListingInputs(false); }
                }}>{listingInputs ? "Listing input devices…" : "List input devices (approval required)"}</button>
              {inputNotice && <p role="status">{inputNotice}</p>}
              <label>Meeting input device<select value={inputIndex} disabled={voiceBusy || listingInputs}
                onChange={event => setInputIndex(event.target.value)}>
                <option value="">Operating system default</option>
                {voiceDevices.map(device => <option key={device.index} value={String(device.index)}>
                  {device.name} · input {device.index} · audio host {device.hostapi}
                </option>)}
              </select></label>
              <p className="muted">A selected input is checked again after microphone approval. If its identity changed, list devices again before recording.</p>
              <label>New workspace WAV path<input value={voiceNotePath} disabled={voiceBusy} onChange={(event) => setVoiceNotePath(event.target.value)} /></label>
              <label>Maximum recording duration<select value={voiceRecordingDuration} disabled={voiceBusy} onChange={(event) => setVoiceRecordingDuration(Number(event.target.value))}>
                {[5, 30, 60, 120, 300].map((seconds) => <option key={seconds} value={seconds}>{seconds} seconds</option>)}
              </select></label>
              <p className="muted">Microphone approval is required. Recording stops at the selected limit. Leaving Voice requests a stop and skips transcription. The WAV is created locally without overwriting an existing file.</p>
              <button type="button" disabled={!status.connected || voiceBusy || listingInputs || (!!inputIndex && !selectedInput) || !!voiceTranscriptReview || !voiceCapabilities?.audio_devices || !voiceCapabilities?.local_stt || !voiceNotePath.trim() || !voiceModel.trim()} onClick={() => void recordAndTranscribeVoice(selectedInput)}>Record and transcribe locally</button>
              {voiceRecordingSession && <button type="button" disabled={!status.connected} onClick={() => void stopVoiceMeetingRecording()}>Stop local recording</button>}
              {voiceRecordingNotice && <p role="status">{voiceRecordingNotice}</p>}
            </fieldset>
            <p className="muted">The selected on-device Whisper model transcribes after recording. Microphone and transcription each require approval. No audio or transcript is uploaded or sent to chat.</p>
            </section>
            <section>
            <h3>Speech and voice notes</h3>
            {voiceTranscriptStatus && <p role="status" aria-live="polite">{voiceTranscriptStatus}</p>}
            <Suspense fallback={<p role="status">Loading local transcript review…</p>}>
              <VoiceTranscriptMergeReview review={voiceTranscriptReview} transcript={voiceText} disabled={voiceBusy || voiceMeetingSaving}
                onApply={text => { updateVoiceTranscript(text); setVoiceTranscriptStatus("Reviewed local transcript updated. Nothing was sent or saved."); }}
                onDiscard={() => setVoiceTranscriptReview(null)} />
            </Suspense>
            <label>Transcription or text to speak<textarea value={voiceText} disabled={voiceMeetingSaving || voiceBusy} onChange={(event) => updateVoiceTranscript(event.target.value)} rows={4} /></label>
            <Suspense fallback={<p role="status">Loading local transcript corrections…</p>}>
              <VoiceTranscriptCorrections transcript={voiceText} disabled={voiceBusy || voiceMeetingSaving || !!voiceTranscriptReview}
                onApply={text => { updateVoiceTranscript(text); setVoiceTranscriptStatus("Transcript updated locally. Nothing was sent or saved."); }} />
            </Suspense>
            <Suspense fallback={<p role="status">Loading local transcript file review…</p>}>
              <VoiceTranscriptFileReview title={voiceMeetingTitle} transcript={voiceText} disabled={voiceBusy || voiceMeetingSaving || !!voiceTranscriptReview}
                onRestore={value => { setVoiceMeetingTitle(value.title); updateVoiceTranscript(value.transcript); setVoiceTranscriptStatus("Local transcript updated. Nothing was sent or saved."); }} />
            </Suspense>
            <button type="button" disabled={!voiceText.trim() || voiceText.length > 20_000} onClick={useVoiceTranscriptInChat}>Use transcript in chat</button>
            <section className="candidate meeting-drafts" aria-label="Meeting draft tools">
              <h3>Prepare meeting drafts</h3>
              <p className="muted">These actions open an editable, unsent Chat draft. The transcript goes to your selected provider only if you press Send; provider retention and usage confirmation apply. Sending in normal Chat also stores the conversation in local history. Start Temporary Chat first if you do not want OMNI-X to keep that history.</p>
              <button type="button" disabled={!voiceText.trim() || voiceText.length > 20_000} onClick={() => prepareMeetingPrompt("summary")}>Draft meeting summary</button>
              <button type="button" disabled={!voiceText.trim() || voiceText.length > 20_000} onClick={() => prepareMeetingPrompt("decisions-actions")}>Extract decisions and actions</button>
              <button type="button" disabled={!voiceText.trim() || voiceText.length > 20_000} onClick={() => prepareMeetingPrompt("follow-up")}>Draft follow-up email</button>
            </section>
            <Suspense fallback={<p role="status">Loading local minutes review…</p>}>
              <MeetingMinutesReview transcript={voiceText} onStage={stageReviewedLocalDraft} />
            </Suspense>
            <Suspense fallback={<p role="status">Loading local action review…</p>}>
              <MeetingActionRegister transcript={voiceText} onTask={prepareReviewedMeetingActionDraft} onStudio={stageReviewedLocalDraft} />
            </Suspense>
            <section className="candidate voice-action-tasks" aria-label="Prepare meeting actions as task drafts">
              <h3>Prepare reviewed actions as tasks</h3>
              <p className="muted">This local scan recognises only lines labelled “Action:” or bullets under an “Actions:” heading; it does not ask AI to infer commitments. Review or edit the untrusted action text, then prepare it in Task Queue. It remains an unsent draft until you choose Queue task.</p>
              <button type="button" disabled={!voiceMeetingTools || !voiceText.trim() || voiceText.length > 20_000} onClick={reviewMeetingActions}>Find explicitly labelled actions</button>
              {voiceActions.length > 0 && <>
                <label>Review extracted actions, one per line<textarea aria-label="Review extracted meeting actions" rows={Math.min(6, voiceActions.length)} maxLength={6000} value={voiceActions.join("\n")} onChange={(event) => { setVoiceActions(event.target.value.split(/\r?\n/).slice(0, 12).map((line) => line.slice(0, 500))); setVoiceActionStatus("Edited actions remain untrusted source text. Review them again before preparing any task."); }} /></label>
                <div className="voice-action-list">{voiceActions.map((action, index) => action.trim() && <article className="candidate" key={`meeting-action-${index}`}><strong>Action {index + 1}</strong><span>{action.trim()}</span><button type="button" aria-label={`Prepare meeting action ${index + 1} as task draft`} disabled={action.trim().length > 500} onClick={() => prepareMeetingActionTask(action, index)}>Prepare task draft</button></article>)}</div>
              </>}
              {voiceActionStatus && <p className="muted" role="status">{voiceActionStatus}</p>}
            </section>
            <section className="candidate voice-action-tasks" aria-label="Review explicit meeting decisions">
              <h3>Review meeting decisions locally</h3>
              <p className="muted">Find only “Decision:” lines or bullets beneath a “Decisions:” heading. Edit the extracted text, then stage an unsaved Studio draft. No model is asked to infer a decision, and no note is created until you review and save it in Studio.</p>
              <button type="button" disabled={!voiceMeetingTools || !voiceText.trim() || voiceText.length > 20_000} onClick={reviewMeetingDecisions}>Find explicitly labelled decisions</button>
              {voiceDecisions.length > 0 && <>
                <label>Review decisions, one per line<textarea aria-label="Review extracted meeting decisions" rows={Math.min(6, voiceDecisions.length)} maxLength={6000} value={voiceDecisions.join("\n")} onChange={(event) => { setVoiceDecisions(event.target.value.split(/\r?\n/)); setVoiceDecisionStatus("Edited decisions remain untrusted transcript content. Review them before staging Studio."); }} /></label>
                {(voiceDecisions.length > 12 || voiceDecisions.some((item) => item.length > 500)) && <p role="alert">Review at most twelve decisions, each at most 500 characters. No text has been discarded.</p>}
                <button type="button" disabled={!voiceMeetingTools || !voiceDecisions.some((item) => item.trim()) || voiceDecisions.length > 12 || voiceDecisions.some((item) => item.length > 500)} onClick={stageMeetingDecisionsInStudio}>Stage decisions in Studio</button>
              </>}
              {voiceDecisionStatus && <p className="muted" role="status">{voiceDecisionStatus}</p>}
            </section>
            <section className="candidate voice-brain-save" aria-label="Save voice transcript to Brain">
              <h3>Keep a local meeting record</h3>
              <p className="muted">Preview the exact note text and destination before creating a new Brain note. The transcript is kept as untrusted, inert text. This action never overwrites an existing note or calls a provider.</p>
              <label>Meeting note title<input aria-label="Meeting note title" maxLength={100} value={voiceMeetingTitle} disabled={voiceMeetingSaving} onChange={(event) => { setVoiceMeetingTitle(event.target.value); setVoiceMeetingReview(null); setVoiceMeetingSavedPath(""); setVoiceMeetingSaveStatus(""); }} /></label>
              <label>New Brain note path<input aria-label="New Brain note path" maxLength={400} value={voiceMeetingNotePath} disabled={voiceMeetingSaving} onChange={(event) => { setVoiceMeetingNotePath(event.target.value); setVoiceMeetingReview(null); setVoiceMeetingSavedPath(""); setVoiceMeetingSaveStatus(""); }} /></label>
              <button type="button" disabled={!voiceMeetingTools || voiceMeetingSaving || !voiceText.trim() || voiceText.length > 20_000 || !voiceMeetingTitle.trim() || !voiceMeetingTools.meetingDestinationAvailable(voiceMeetingNotePath, voiceMeetingUnconfirmed)} onClick={previewVoiceMeetingRecord}>Preview exact local note</button>
              {voiceMeetingReview && <div className="candidate" role="group" aria-label="Review exact local meeting record"><p className="muted">New local destination: {voiceMeetingReview.path}. Review all text below, including the untrusted transcript. The source transcript remains in this window after saving.</p><textarea className="document-preview" aria-label="Exact meeting record note review" readOnly rows={12} value={voiceMeetingReview.content} /><button type="button" disabled={!voiceMeetingTools || voiceMeetingSaving || !status.connected || !voiceMeetingTools.meetingDestinationAvailable(voiceMeetingNotePath, voiceMeetingUnconfirmed) || !voiceMeetingTools.meetingRecordMatchesReview(voiceMeetingReview, voiceMeetingNotePath, voiceMeetingTitle, voiceText)} onClick={() => void saveVoiceTranscriptToBrain()}>{voiceMeetingSaving ? "Creating and verifying…" : "Create reviewed Brain note"}</button><button type="button" disabled={voiceMeetingSaving} onClick={() => { setVoiceMeetingReview(null); setVoiceMeetingSaveStatus("Meeting note preview dismissed. No note was created."); }}>Cancel note creation</button></div>}
              {voiceMeetingSaveStatus && <p role="status" aria-live="polite">{voiceMeetingSaveStatus}</p>}
              {voiceMeetingUnconfirmed.length > 0 && <div className="candidate" role="alert"><p>These create-only outcomes are unconfirmed. Each destination stays locked in this window until an authenticated read confirms the exact reviewed note or a fixed missing-note response. Changing the transcript or title does not clear the lock; existing notes are never overwritten.</p>{voiceMeetingUnconfirmed.map((note) => <button type="button" key={note.path} disabled={!voiceMeetingTools || !status.connected || voiceMeetingSaving} onClick={() => void inspectUnconfirmedMeetingRecord(note)}>Check exact meeting note {note.path}</button>)}</div>}
              {voiceMeetingSavedPath && <button type="button" disabled={!status.connected || voiceMeetingSaving} onClick={() => { navigateTo("Memory", "Brain"); void openNote(voiceMeetingSavedPath); }}>Open verified meeting note</button>}
            </section>
            <label>Local Windows voice<select aria-label="Local Windows voice" value={localSpeechVoice} disabled={localSpeechVoices.length === 0} onChange={(event) => setLocalSpeechVoice(event.target.value)}>
              {localSpeechVoices.length === 0 ? <option value="">No local voices available</option> : localSpeechVoices.map((voice) => <option key={voice.voiceURI} value={voice.voiceURI}>{voice.name} · {voice.lang}</option>)}
            </select></label>
            <button type="button" disabled={!voiceText.trim() || voiceText.length > 20_000 || localSpeechVoices.length === 0} onClick={speakWithLocalWindowsVoice}>Speak with local Windows voice</button>
            <button type="button" disabled={!localSpeechActive && !localSpeechStatus.startsWith("Starting")} onClick={stopLocalWindowsSpeech}>Stop local speech</button>
            <p className="muted" role="status" aria-live="polite">{localSpeechStatus || (localSpeechVoices.length === 0 ? "No device-local WebView voice is exposed. Install a Windows speech voice to use this path." : "Playback stays on this device and starts only when you select Speak. Text is not sent to a speech service.")}</p>
            <button disabled={!status.connected || !voiceCapabilities?.local_tts || !voiceText.trim()} onClick={() => void speakVoice()}>Speak locally</button><button disabled={!status.connected || voiceBusy || !voiceCapabilities?.audio_devices || !voiceNotePath.trim()} onClick={() => void recordVoiceNote()}>Record a 5-second note with default input</button>
            <p className="muted">Recording and speech require approved local audio components. Wake-word activation is unavailable.</p>
            </section>
            </div>
          </section>
  );
}
