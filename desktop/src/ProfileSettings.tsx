import type { ChangeEvent, Dispatch, SetStateAction } from "react";
import type { ModelInfo } from "./model-view-types";
import type { ProfilePreferences } from "./profile-settings-types";
import type { WritingStyleObservation, WritingStyleProfile } from "./writing-style";
import logo from "./assets/website-logo-256.png";

type ProfileSettingsProps = {
  profile: ProfilePreferences; updateProfile: (key: keyof ProfilePreferences, value: string) => void;
  handleProfilePicture: (event: ChangeEvent<HTMLInputElement>) => void;
  writingSample: string; setWritingSample: Dispatch<SetStateAction<string>>;
  learnCommunicationPreference: () => void; writingStyleError: string;
  writingStyleObservation?: WritingStyleObservation; writingStyleChoice: string;
  setWritingStyleChoice: Dispatch<SetStateAction<string>>;
  writingStyleDraft?: WritingStyleProfile; setWritingStyleDraft: Dispatch<SetStateAction<WritingStyleProfile | undefined>>;
  applyLearnedCommunicationPreference: () => void; learnedWritingStyle?: WritingStyleProfile;
  writingStyleEnabled: boolean; setWritingStyleEnabled: Dispatch<SetStateAction<boolean>>;
  clearLearnedWritingStyle: () => void; changeContentPreference: (value: string) => Promise<void>;
  connected: boolean; modelsLoading: boolean; models: ModelInfo[]; provider: string;
  openModels: () => void; model: string; reasoningSupported: boolean; applyProfileDefaults: () => Promise<void>;
};

export default function ProfileSettings({
  profile, updateProfile, handleProfilePicture, writingSample, setWritingSample,
  learnCommunicationPreference, writingStyleError, writingStyleObservation, writingStyleChoice,
  setWritingStyleChoice, writingStyleDraft, setWritingStyleDraft, applyLearnedCommunicationPreference,
  learnedWritingStyle, writingStyleEnabled, setWritingStyleEnabled, clearLearnedWritingStyle,
  changeContentPreference, connected, modelsLoading, models, provider, openModels, model,
  reasoningSupported, applyProfileDefaults,
}: ProfileSettingsProps) {
  return (
    <div className="profile-settings settings-grid">
              <section className="profile-identity">
                <h3>Profile</h3><p className="muted">Your profile and avatar stay on this device. They never change OMNI-X permissions or branding.</p>
                <div className="profile-preview"><span className="profile-avatar large" style={{ background: profile.avatarBackground }}>{profile.picture ? <img src={profile.picture} alt="" /> : profile.avatar === "logo" ? <img src={logo} alt="" /> : (profile.nickname || profile.displayName || "U").trim().slice(0, 1).toUpperCase()}</span><div><strong>{profile.displayName || profile.nickname || "Your profile"}</strong><small>{profile.nickname ? `@${profile.nickname}` : "Local profile"}</small></div></div>
                <label>Display name<input maxLength={80} value={profile.displayName} onChange={(event) => updateProfile("displayName", event.target.value)} autoComplete="nickname" /></label>
                <label>Username or nickname<input maxLength={40} value={profile.nickname} onChange={(event) => updateProfile("nickname", event.target.value)} /></label>
                <label>Personal description<textarea maxLength={500} rows={3} value={profile.description} onChange={(event) => updateProfile("description", event.target.value)} /></label>
                <label>Profile image<input type="file" accept="image/png,image/jpeg,image/webp" onChange={handleProfilePicture} /></label>
                <small className="muted">PNG, JPEG or WebP, up to 512 KB. Stored locally in this app profile.</small>
                <label>Built-in avatar<select value={profile.avatar} onChange={(event) => { updateProfile("avatar", event.target.value); updateProfile("picture", ""); }}><option value="initials">Initials</option><option value="logo">OMNI-X mark</option></select></label>
                <label>Avatar background<select value={profile.avatarBackground} onChange={(event) => updateProfile("avatarBackground", event.target.value)}><option value="#171717">Black</option><option value="#303030">Charcoal</option><option value="#555555">Grey</option><option value="#f0f0f0">White</option></select></label>
              </section>
              <section className="profile-defaults">
                <h3>Working preferences</h3>
                <label>Preferred language<select value={profile.language} onChange={(event) => updateProfile("language", event.target.value)}><option>English (UK)</option><option>English (US)</option><option>French</option><option>German</option><option>Spanish</option></select></label>
                <label>Time zone<input maxLength={64} value={profile.timeZone} onChange={(event) => updateProfile("timeZone", event.target.value)} /></label>
                <label>Communication preference<select value={profile.communication} onChange={(event) => updateProfile("communication", event.target.value)} onBlur={(event) => updateProfile("communication", event.target.value)}><option value="balanced">Balanced</option><option value="concise">Concise</option><option value="detailed">Detailed</option></select></label>
                <section className="candidate writing-style-learner" aria-label="Learn a communication preference from an example">
                  <h4>Learn from an authorised example</h4>
                  <p className="muted">Style traits are calculated on this device; the example itself is never saved or sent. Review the traits before saving. Nothing is sent to a provider unless you separately enable the style in Settings.</p>
                  <label>Writing sample for local style analysis<textarea aria-label="Authorised writing sample" value={writingSample} maxLength={10_000} rows={4} onChange={(event) => setWritingSample(event.target.value)} placeholder="Paste text you are authorised to use" /></label>
                  <button type="button" disabled={writingSample.trim().length < 80} onClick={learnCommunicationPreference}>Analyse writing sample locally</button>
                  {writingStyleError && <p role="alert">{writingStyleError}</p>}
                  {writingStyleObservation && <div role="status" aria-label="Writing sample analysis">
                    <p>Writing sample analysed locally and discarded. {writingStyleObservation.wordCount} words across {writingStyleObservation.sentenceCount} sentences; average {writingStyleObservation.averageWordsPerSentence} words per sentence.</p>
                    <p>{writingStyleObservation.reason}</p>
                    <label>Reviewed communication preference<select aria-label="Reviewed communication preference" value={writingStyleChoice} onChange={(event) => setWritingStyleChoice(event.target.value as ProfilePreferences["communication"])}><option value="concise">Concise</option><option value="balanced">Balanced</option><option value="detailed">Detailed</option></select></label>
                    {writingStyleDraft && <div className="settings-grid" aria-label="Review writing style traits">
                      <label>Sentence length<select aria-label="Reviewed sentence length" value={writingStyleDraft.sentenceLength} onChange={(event) => setWritingStyleDraft((current) => current ? { ...current, sentenceLength: event.target.value as WritingStyleProfile["sentenceLength"] } : current)}><option value="short">Short</option><option value="mixed">Mixed</option><option value="long">Long</option></select></label>
                      <label>Formatting<select aria-label="Reviewed writing format" value={writingStyleDraft.formatting} onChange={(event) => setWritingStyleDraft((current) => current ? { ...current, formatting: event.target.value as WritingStyleProfile["formatting"] } : current)}><option value="prose">Mostly prose</option><option value="mixed">Mixed</option><option value="bullets">Bullets</option></select></label>
                      <label>Voice<select aria-label="Reviewed writing voice" value={writingStyleDraft.voice} onChange={(event) => setWritingStyleDraft((current) => current ? { ...current, voice: event.target.value as WritingStyleProfile["voice"] } : current)}><option value="neutral">Neutral</option><option value="first-person">First person</option></select></label>
                      <label>Contractions<select aria-label="Reviewed use of contractions" value={writingStyleDraft.contractions} onChange={(event) => setWritingStyleDraft((current) => current ? { ...current, contractions: event.target.value as WritingStyleProfile["contractions"] } : current)}><option value="rare">Rarely</option><option value="some">Sometimes</option></select></label>
                    </div>}
                    <button type="button" className="primary-action" disabled={!writingStyleDraft} onClick={applyLearnedCommunicationPreference}>Save reviewed style profile</button>
                  </div>}
                  {learnedWritingStyle && <div className="saved-style-profile" aria-label="Saved writing style profile"><strong>Saved style profile</strong><p>{learnedWritingStyle.sentenceLength} sentences · {learnedWritingStyle.formatting} · {learnedWritingStyle.voice} voice · contractions {learnedWritingStyle.contractions}</p><label className="checkbox-row"><input aria-label="Use learned writing style in chats" type="checkbox" checked={writingStyleEnabled} onChange={(event) => setWritingStyleEnabled(event.target.checked)} /> Include these derived traits in future chat requests</label><small>When enabled, only these reviewed traits are sent with your prompt to the selected provider. The source example is not retained. This affects wording only, never permissions or spending.</small><button type="button" onClick={clearLearnedWritingStyle}>Delete style profile</button></div>}
                </section>
                <label>Default assistant behaviour<select value={profile.assistantBehaviour} onChange={(event) => { updateProfile("assistantBehaviour", event.target.value); void changeContentPreference(event.target.value); }}><option value="standard">Standard</option><option value="creative">Creative</option><option value="open">Open</option></select></label>
                <label>Default model<select value={profile.defaultModel} disabled={!connected || modelsLoading} onChange={(event) => updateProfile("defaultModel", event.target.value)}><option value="">Use current runtime model</option>{models.filter((item) => item.free || (provider === "chatgpt" && item.billing_source === "chatgpt-plan")).map((item) => <option value={item.id} key={item.id}>{item.display_name || item.id} · {item.free ? "verified free" : "ChatGPT plan"}</option>)}</select></label>
                {models.length === 0 && <button type="button" onClick={() => openModels()}>Load available models</button>}
                <label>Default reasoning effort<select value={profile.defaultReasoning} onInput={(event) => updateProfile("defaultReasoning", event.currentTarget.value)} onChange={(event) => updateProfile("defaultReasoning", event.target.value)} onBlur={(event) => updateProfile("defaultReasoning", event.target.value)}><option value="low">Low</option><option value="standard">Standard</option><option value="high">High</option></select></label>
                <p className="muted">{provider === "nvidia" && model === "nvidia/nemotron-3-ultra-550b-a55b" ? "Applied to the documented NVIDIA NIM model: Low disables reasoning, Standard maps to medium, and High maps to high. Higher effort may consume more account quota or cost; no route fallback occurs." : reasoningSupported ? "Applied to direct OpenAI GPT-5.2 requests as low, medium or high. Existing route and spending rules still apply; an unsupported response will not fall back to another provider." : "Saved for a compatible route. The current provider/model does not match the verified control, so OMNI-X sends no reasoning override."} Higher effort may use more billable reasoning tokens.</p>
                <label>Default execution mode<select value={profile.defaultMode} onChange={(event) => updateProfile("defaultMode", event.target.value)}><option value="FREE">Strict Free</option><option value="SMART">Smart</option><option value="PERFORMANCE">Performance</option></select></label>
                <button type="button" className="primary-action" disabled={!connected} onClick={() => void applyProfileDefaults()}>Apply supported defaults</button>
              </section>
            </div>
  );
}
