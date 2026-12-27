import type { ChangeEvent } from "react";
import type { AppearancePreferences } from "./workspace-settings-types";
import type { ProfilePreferences } from "./profile-settings-types";
import type { OnboardingState } from "./onboarding-state";
import logo from "./assets/website-logo-256.png";

type Props = {
  state: OnboardingState;
  profile: ProfilePreferences;
  updateProfile: (key: keyof ProfilePreferences, value: string) => void;
  handleProfilePicture: (event: ChangeEvent<HTMLInputElement>) => void;
  appearance: AppearancePreferences;
  updateAppearance: <K extends keyof AppearancePreferences>(key: K, value: AppearancePreferences[K]) => void;
  connected: boolean;
  modelsLoading: boolean;
  modelCount: number;
  onState: (state: OnboardingState) => void;
  onOpenModels: () => void;
  onStartChat: () => void;
};

const stepNames = ["Welcome", "You", "Look and feel", "About you", "Communication", "Connect AI", "Try OMNI-X"];

export default function OnboardingJourney({ state, profile, updateProfile, handleProfilePicture, appearance, updateAppearance,
  connected, modelsLoading, modelCount, onState, onOpenModels, onStartChat }: Props) {
  const step = Math.max(0, Math.min(6, state.step));
  const next = () => onState({ ...state, step: Math.min(6, step + 1) });
  const skip = () => onState({ ...state, skipped: true });
  const finish = () => onState({ ...state, completed: true, skipped: false, tutorialSeen: true });
  return <div className="onboarding-backdrop" role="dialog" aria-modal="true" aria-labelledby="onboarding-title">
    <section className="onboarding-card">
      <header className="onboarding-header"><img src={logo} alt="OMNI-X" /><div><span className="eyebrow">A calmer way to work with AI</span><strong id="onboarding-title">{stepNames[step]}</strong></div><button type="button" className="onboarding-skip" onClick={skip}>Skip setup</button></header>
      <div className="onboarding-progress" aria-label={`Setup step ${step + 1} of 7`}><span style={{ width: `${((step + 1) / 7) * 100}%` }} /></div>
      {step === 0 && <div className="onboarding-panel onboarding-welcome"><img className="onboarding-mark" src={logo} alt="" /><h1>Welcome to OMNI-X</h1><p>Your private workspace for conversations, knowledge and guided automation. You can change anything later, and optional steps can be skipped.</p><button type="button" className="primary-action" onClick={next}>Get started</button></div>}
      {step === 1 && <div className="onboarding-panel"><h2>Make it yours</h2><p className="muted">A preferred name stays on this device and helps OMNI-X address you naturally.</p><label>Preferred name<input autoFocus maxLength={80} value={profile.displayName} onChange={event => updateProfile("displayName", event.target.value)} placeholder="What should OMNI-X call you?" /></label><label>Profile picture <input type="file" accept="image/png,image/jpeg,image/webp" onChange={handleProfilePicture} /></label><small className="muted">Optional · PNG, JPEG or WebP up to 512 KB.</small><div className="onboarding-actions"><button type="button" onClick={next}>Continue</button><button type="button" className="quiet-action" onClick={next}>Skip this step</button></div></div>}
      {step === 2 && <div className="onboarding-panel"><h2>Choose your starting point</h2><div className="onboarding-two-col"><label>Language<select value={profile.language} onChange={event => updateProfile("language", event.target.value)}><option>English (UK)</option><option>English (US)</option><option>French</option><option>German</option><option>Spanish</option></select></label><label>Appearance<select value={appearance.theme} onChange={event => updateAppearance("theme", event.target.value as AppearancePreferences["theme"])}><option value="system">Use system setting</option><option value="dark">Dark</option><option value="light">Light</option></select></label></div><label className="checkbox-row"><input type="checkbox" checked={appearance.reducedMotion} onChange={event => updateAppearance("reducedMotion", event.target.checked)} /> Reduce motion</label><div className="onboarding-actions"><button type="button" onClick={next}>Continue</button></div></div>}
      {step === 3 && <div className="onboarding-panel"><h2>Tell OMNI-X what matters</h2><p className="muted">These are optional local preferences. They are not sent to a provider unless a relevant request explicitly permits them.</p><label>Occupation or role<input maxLength={120} value={profile.occupation ?? ""} onChange={event => updateProfile("occupation", event.target.value)} placeholder="For example, designer or student" /></label><label>Interests<textarea maxLength={300} rows={2} value={profile.interests ?? ""} onChange={event => updateProfile("interests", event.target.value)} placeholder="Topics you often work with" /></label><label>How do you plan to use OMNI-X?<select value={profile.intendedUse ?? "general"} onChange={event => updateProfile("intendedUse", event.target.value)}><option value="general">A bit of everything</option><option value="work">Work and projects</option><option value="learning">Learning and research</option><option value="creative">Creative work</option><option value="personal">Personal organisation</option></select></label><div className="onboarding-actions"><button type="button" onClick={next}>Continue</button><button type="button" className="quiet-action" onClick={next}>Skip this step</button></div></div>}
      {step === 4 && <div className="onboarding-panel"><h2>Set the tone</h2><p className="muted">You can change this any time in Settings → Personalisation.</p><div className="onboarding-choice-grid">{([["balanced", "Balanced", "Clear detail without unnecessary length"], ["concise", "Concise", "Short, focused answers"], ["detailed", "Detailed", "More context and explanation"]] as const).map(([value, title, description]) => <button type="button" className={profile.communication === value ? "onboarding-choice selected" : "onboarding-choice"} key={value} onClick={() => updateProfile("communication", value)}><strong>{title}</strong><span>{description}</span></button>)}</div><div className="onboarding-actions"><button type="button" onClick={next}>Continue</button></div></div>}
      {step === 5 && <div className="onboarding-panel"><h2>Connect an AI provider</h2><p className="muted">You can use OMNI-X locally before connecting anything. When you are ready, choose a provider and review its permissions and billing status.</p><div className={`onboarding-connection ${connected ? "connected" : ""}`} role="status"><span className="status-dot" /><div><strong>{connected ? "Local runtime connected" : "No provider selected yet"}</strong><small>{connected ? `${modelCount} verified model${modelCount === 1 ? "" : "s"} available` : "Nothing has been sent and no provider is required to finish setup."}</small></div></div><button type="button" onClick={onOpenModels}>{modelsLoading ? "Discovering models…" : connected ? "Review AI models" : "Choose a provider"}</button><div className="onboarding-actions"><button type="button" onClick={next}>Continue</button><button type="button" className="quiet-action" onClick={next}>Skip for now</button></div></div>}
      {step === 6 && <div className="onboarding-panel"><h2>Meet your workspace</h2><p className="muted">Chat is ready for your first conversation. Brain keeps local knowledge, Workforce coordinates specialists, Goal Mode guides multi-step objectives, and Guardian reviews sensitive actions before they run.</p><div className="onboarding-capabilities"><span>Chat</span><span>Brain</span><span>Workforce</span><span>Goal Mode</span><span>Guardian</span></div><div className="onboarding-actions"><button type="button" className="primary-action" onClick={() => { finish(); onStartChat(); }}>Start a conversation</button><button type="button" className="quiet-action" onClick={finish}>Finish setup</button></div></div>}
    </section>
  </div>;
}
