import { lazy, Suspense, type Dispatch, type SetStateAction, type RefObject, type ChangeEvent } from "react";
import { FeatureLoadBoundary } from "./FeatureLoadBoundary";
import type { AppearancePreferences, WorkspaceProfile } from "./workspace-settings-types";
import type { ProfilePreferences } from "./profile-settings-types";
import type { WorkspaceProfileImportReview } from "./workspace-profile-import";
import type { WorkspacePreferenceUndo } from "./workspace-activation";

const CustomInstructions = lazy(() => import("./CustomInstructions"));
const WorkspaceProfileUpdate = lazy(() => import("./WorkspaceProfileUpdate").then((module) => ({ default: module.WorkspaceProfileUpdate })));
type Setter<T> = Dispatch<SetStateAction<T>>;
type Named = { id: string; name: string };
type Props = {
  connected: boolean; instructionsDisabled: boolean; stageCustomInstructions: (draft: string) => boolean;
  appearance: AppearancePreferences; updateAppearance: <K extends keyof AppearancePreferences>(key: K, value: AppearancePreferences[K]) => void;
  sidebarCollapsed: boolean; setSidebarCollapsed: Setter<boolean>;
  workspaceProfilesState: "unloaded" | "ready" | "error"; refreshWorkspaceProfiles: () => boolean;
  workspaceProfileImportRevisionRef: RefObject<number>; setWorkspaceProfileImportReview: Setter<WorkspaceProfileImportReview | undefined>;
  setWorkspaceProfileNotice: Setter<string>; workspaceProfileName: string; setWorkspaceProfileName: Setter<string>;
  workspaceProfiles: WorkspaceProfile[]; saveWorkspaceProfile: () => void;
  workspaceProfileImportOpen: boolean; setWorkspaceProfileImportOpen: Setter<boolean>;
  loadWorkspaceProfileFile: (event: ChangeEvent<HTMLInputElement>) => Promise<unknown>;
  workspaceProfileImport: string; setWorkspaceProfileImport: Setter<string>; reviewWorkspaceProfile: () => Promise<unknown>;
  workspaceProfileImportReview?: WorkspaceProfileImportReview; importWorkspaceProfile: () => Promise<unknown>;
  workspaceProfileNotice: string; workspacePreferenceUndo: WorkspacePreferenceUndo | null;
  restoreWorkspacePreferences: () => void; setWorkspacePreferenceUndo: Setter<WorkspacePreferenceUndo | null>;
  workforce: Named[]; workflows: Named[]; workspaceActivationBusy: boolean; workspaceProfileExportBusy: boolean;
  applyWorkspaceProfile: (item: WorkspaceProfile) => Promise<unknown>; exportWorkspaceProfile: (item: WorkspaceProfile) => Promise<unknown>;
  deleteWorkspaceProfile: (item: WorkspaceProfile) => void; profile: ProfilePreferences;
};
export default function AppearanceWorkspace(props: Props) {
  const { connected, instructionsDisabled, stageCustomInstructions, appearance, updateAppearance, sidebarCollapsed,
    setSidebarCollapsed, workspaceProfilesState, refreshWorkspaceProfiles, workspaceProfileImportRevisionRef,
    setWorkspaceProfileImportReview, setWorkspaceProfileNotice, workspaceProfileName, setWorkspaceProfileName,
    workspaceProfiles, saveWorkspaceProfile, workspaceProfileImportOpen, setWorkspaceProfileImportOpen,
    loadWorkspaceProfileFile, workspaceProfileImport, setWorkspaceProfileImport, reviewWorkspaceProfile,
    workspaceProfileImportReview, importWorkspaceProfile, workspaceProfileNotice, workspacePreferenceUndo,
    restoreWorkspacePreferences, setWorkspacePreferenceUndo, workforce, workflows, workspaceActivationBusy,
    workspaceProfileExportBusy, applyWorkspaceProfile, exportWorkspaceProfile, deleteWorkspaceProfile, profile } = props;
  return (
<section className="appearance-settings settings-grid">
              <div><h3>Appearance</h3><p className="muted">The default is the approved black and white workspace. Layout choices are local and cannot grant runtime capabilities.</p>
                <label>Theme<select value={appearance.theme} onChange={(event) => updateAppearance("theme", event.target.value as AppearancePreferences["theme"])}><option value="dark">Dark</option><option value="light">Light</option><option value="system">System</option></select></label>
                <label>Interface density<select value={appearance.density} onChange={(event) => updateAppearance("density", event.target.value as AppearancePreferences["density"])}><option value="comfortable">Comfortable</option><option value="compact">Compact</option></select></label>
                <label>Font size · {appearance.fontSize}px<input type="range" min="12" max="18" step="1" value={appearance.fontSize} onChange={(event) => updateAppearance("fontSize", Number(event.target.value))} /></label>
                <label>Sidebar width · {appearance.sidebarWidth}px<input type="range" min="208" max="300" step="4" value={appearance.sidebarWidth} disabled={sidebarCollapsed} onChange={(event) => updateAppearance("sidebarWidth", Number(event.target.value))} /></label>
                <label>Mission Control width · {appearance.contextWidth}px<input type="range" min="280" max="440" step="4" value={appearance.contextWidth} onChange={(event) => updateAppearance("contextWidth", Number(event.target.value))} /></label>
                <label>Monochrome accent<select value={appearance.accent} onChange={(event) => updateAppearance("accent", event.target.value as AppearancePreferences["accent"])}><option value="white">White</option><option value="silver">Silver</option><option value="grey">Grey</option></select></label>
              </div>
              <div className="appearance-options"><h3>Workspace layout</h3>
                <label className="checkbox-row"><input type="checkbox" checked={appearance.contextVisible} onChange={(event) => updateAppearance("contextVisible", event.target.checked)} /> Show Mission Control panel by default</label>
                <label className="checkbox-row"><input type="checkbox" checked={appearance.reducedMotion} onChange={(event) => updateAppearance("reducedMotion", event.target.checked)} /> Reduce interface motion</label>
                <button type="button" onClick={() => setSidebarCollapsed((value) => !value)}>{sidebarCollapsed ? "Expand" : "Collapse"} navigation sidebar</button>
                {workspaceProfilesState !== "ready" ? <section className="workspace-profile-manager" aria-label="Saved workspace profiles"><h3>Workspace profiles</h3>
                  {workspaceProfilesState === "error" ? <><p role="alert">Saved workspace profiles could not be read. Existing data was left unchanged.</p><button type="button" onClick={refreshWorkspaceProfiles}>Retry loading profiles</button></> : <p role="status">Loading workspace profiles…</p>}
                </section> : <section className="workspace-profile-manager" aria-label="Saved workspace profiles"><h3>Workspace profiles</h3>
                  <button type="button" onClick={() => { ++workspaceProfileImportRevisionRef.current; setWorkspaceProfileImportReview(undefined); if (refreshWorkspaceProfiles()) setWorkspaceProfileNotice("Saved profiles reloaded from this device."); }}>Reload saved profiles</button>
                  <p className="muted">Save up to 12 local presets for appearance and runtime preferences. Exported profile files contain appearance, communication and reasoning preferences only; they exclude provider and account details, credentials, paths, team references, budgets and approvals. Applying a profile never runs a task.</p>
                  <label>Workspace profile name<input aria-label="Workspace profile name" maxLength={50} value={workspaceProfileName} onChange={(event) => setWorkspaceProfileName(event.target.value)} /></label>
                  <button type="button" disabled={!workspaceProfileName.trim() || workspaceProfiles.length >= 12} onClick={saveWorkspaceProfile}>Save workspace profile</button>
                  <section className="workspace-profile-import" aria-label="Import workspace profile">
                    <button type="button" aria-expanded={workspaceProfileImportOpen} onClick={() => setWorkspaceProfileImportOpen((open) => !open)}>{workspaceProfileImportOpen ? "Close profile import" : "Import from JSON"}</button>
                    {workspaceProfileImportOpen && <>
                      <label>Choose exported profile JSON<input aria-label="Choose exported profile JSON" type="file" accept=".json,application/json" onChange={(event) => void loadWorkspaceProfileFile(event)} /></label>
                      <label>Profile JSON<textarea aria-label="Workspace profile JSON" rows={7} maxLength={65536} value={workspaceProfileImport} onChange={(event) => { ++workspaceProfileImportRevisionRef.current; setWorkspaceProfileImport(event.target.value); setWorkspaceProfileImportReview(undefined); }} placeholder="Choose an exported file or paste its contents" /></label>
                      <button type="button" disabled={!workspaceProfileImport.trim() || workspaceProfiles.length >= 12} onClick={reviewWorkspaceProfile}>Review profile preferences</button>
                      {workspaceProfileImportReview && workspaceProfileImportReview.exactSource === workspaceProfileImport && <section className="candidate" aria-label="Review portable profile preferences"><h4>Profile to import: {workspaceProfileImportReview.profile.name}</h4><p className="muted">Only these local preferences will be added. Provider, account, model, paths, Workforce, workflow, budgets and approvals are excluded. Import does not apply the profile or start a task.</p><dl><div><dt>Theme and accent</dt><dd>{workspaceProfileImportReview.profile.appearance.theme} · {workspaceProfileImportReview.profile.appearance.accent}</dd></div><div><dt>Density and font</dt><dd>{workspaceProfileImportReview.profile.appearance.density} · {workspaceProfileImportReview.profile.appearance.fontSize}px</dd></div><div><dt>Layout widths</dt><dd>Sidebar {workspaceProfileImportReview.profile.appearance.sidebarWidth}px · Mission Control {workspaceProfileImportReview.profile.appearance.contextWidth}px</dd></div><div><dt>Layout options</dt><dd>{workspaceProfileImportReview.profile.sidebarCollapsed ? "Sidebar collapsed" : "Sidebar expanded"} · {workspaceProfileImportReview.profile.appearance.contextVisible ? "Mission Control visible" : "Mission Control hidden"} · {workspaceProfileImportReview.profile.appearance.reducedMotion ? "Reduced motion" : "Standard motion"}</dd></div><div><dt>Communication and reasoning</dt><dd>{workspaceProfileImportReview.profile.communication} · {workspaceProfileImportReview.profile.reasoning}</dd></div></dl><button type="button" disabled={workspaceProfiles.length >= 12} onClick={importWorkspaceProfile}>Confirm import of reviewed profile</button><button type="button" onClick={() => { ++workspaceProfileImportRevisionRef.current; setWorkspaceProfileImportReview(undefined); setWorkspaceProfileNotice("Profile import review cancelled. No profile was added."); }}>Cancel import</button></section>}
                    </>}
                  </section>
                  {workspaceProfileNotice && <p role="status" aria-label={workspaceProfileNotice}>{workspaceProfileNotice}</p>}
                  {workspacePreferenceUndo && <div className="candidate">
                    <p>Restore the previous display and response preferences. Routing and editor selections remain unchanged.</p>
                    <button type="button" onClick={restoreWorkspacePreferences}>Restore previous preferences</button>
                    <button type="button" onClick={() => setWorkspacePreferenceUndo(null)}>Dismiss restore</button>
                  </div>}
                  {workspaceProfiles.map((item) => <article className="workspace-profile-card" aria-label={`Workspace profile ${item.name}`} id={`workspace-profile-${item.id}`} tabIndex={-1} key={item.id}>
                    <strong>{item.name}</strong><span>{item.appearance.density} · {item.appearance.theme} · {item.communication ?? "balanced"} · reasoning {item.reasoning ?? "standard"}</span>
                    <small>{item.provider ? `${item.provider} · ${item.model || "provider default"} · ${item.mode || "mode unchanged"}` : "No saved runtime selection"}
                      {item.workforceId ? ` · Workforce team ${workforce.find((team) => team.id === item.workforceId)?.name ?? "unavailable"}` : ""}
                      {item.workflowId ? ` · workflow ${workflows.find((workflow) => workflow.id === item.workflowId)?.name ?? "unavailable"}` : ""}
                      {item.brainNotePath ? ` · Brain note ${item.brainNotePath}` : ""}</small>
                    <div>
                      <button type="button" disabled={workspaceActivationBusy} aria-label={`Apply workspace profile: ${item.name}`} onClick={() => void applyWorkspaceProfile(item)}>Apply</button>
                      <button type="button" disabled={workspaceProfileExportBusy} aria-label={`Export workspace profile: ${item.name}`} onClick={() => void exportWorkspaceProfile(item)}>Export</button>
                      <button type="button" aria-label={`Delete workspace profile: ${item.name}`} onClick={() => deleteWorkspaceProfile(item)}>Delete</button>
                    </div>
                    <FeatureLoadBoundary feature="Workspace preference update"><Suspense fallback={<p role="status">Loading preference review…</p>}>
                      <WorkspaceProfileUpdate id={item.id} current={{
                        appearance, sidebarCollapsed,
                        communication: profile.communication === "concise" || profile.communication === "detailed" ? profile.communication : "balanced",
                        reasoning: profile.defaultReasoning === "low" || profile.defaultReasoning === "high" ? profile.defaultReasoning : "standard",
                      }} onSaved={() => {
                        ++workspaceProfileImportRevisionRef.current;
                        if (refreshWorkspaceProfiles()) setWorkspaceProfileNotice("Updated the saved workspace profile on this device.");
                      }} />
                    </Suspense></FeatureLoadBoundary>
                  </article>)}
                </section>}
              </div>
              <FeatureLoadBoundary feature="Custom instructions"><Suspense fallback={<p role="status">Loading custom instructions…</p>}><CustomInstructions connected={connected} disabled={instructionsDisabled} onStage={stageCustomInstructions} /></Suspense></FeatureLoadBoundary>
            </section>
  );
}
