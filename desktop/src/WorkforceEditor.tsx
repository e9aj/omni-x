import { useState, type Dispatch, type SetStateAction, type FormEvent } from "react";
import WorkforceKnowledgeReview from "./WorkforceKnowledgeReview";
import type { WorkforceKnowledge } from "./workforce-knowledge";

export type Specialist = { role: string; prompt: string; model?: string; allowed_tools?: string[]; connection_id?: string; agent_id?: string };
export type Workforce = { id: string; name: string; tasks: Specialist[]; shared_context: string; revision: string };
export type WorkforceVersion = { revision: string; name: string; tasks: Specialist[]; shared_context: string; created: number; current: boolean; learning_proposal_id?: string | null };
export type WorkforceHistory = { team_id: string; current_revision: string; versions: WorkforceVersion[]; limit: number };
export type SimulationReport = {
  simulation: true; execution_started: false; approvals_requested: false; provider_calls_sent: false;
  stages?: string[][]; steps?: Array<{ id: string; action: string; assigned_agent?: string | null; model?: string | null; ignored_model_override?: boolean; tools: string[]; blocked_tools?: string[]; required_approval: boolean; approval_condition?: string; possible_file_effects: string[]; external_transfer?: string | null; external_connection_available?: boolean | null; configured_billing?: string | null; risk: string }>;
  agents?: Array<{ index: number; role: string; model: string; tools: string[]; required_approval: boolean; approval_condition?: string; possible_file_effects: string[]; external_transfer?: string | null; external_connection_available?: boolean | null; configured_billing?: string | null; risk: string }>;
  shared_context_transfer?: string; usage: { tokens: string; cost: string };
  policy: { provider: string; model: string; mode: string; tool_policy: string; paid_inference_allowed: boolean };
  limitations: string[]; unavailable_actions?: string[];
};

type Setter<T> = Dispatch<SetStateAction<T>>;
type Props = {
  status: { connected: boolean };
  learningDraftProposalId?: string;
  swarmContext: string; setSwarmContext: Setter<string>;
  swarmExternalAllowed: boolean; setSwarmExternalAllowed: Setter<boolean>;
  swarmTasks: Specialist[]; setSwarmTasks: Setter<Specialist[]>;
  swarmLimit: number; setSwarmLimit: Setter<number>; swarmSubmitting: boolean;
  swarmTokenLimit: number; setSwarmTokenLimit: Setter<number>;
  workforceName: string; setWorkforceName: Setter<string>;
  workforceEditing?: Workforce; setWorkforceEditing: Setter<Workforce | undefined>;
  workforceSaving: boolean; workforce: Workforce[]; workforceSimulation?: SimulationReport;
  workforceHistory?: WorkforceHistory; workforceVersionSelected?: string;
  setWorkforceVersionSelected: Setter<string | undefined>; workforceRestoring: boolean;
  startSwarm: (event: FormEvent, knowledge?: WorkforceKnowledge) => void;
  previewWorkforce: () => Promise<unknown>; saveWorkforce: (update?: boolean) => Promise<unknown>;
  refreshWorkforce: () => Promise<unknown>; deleteWorkforce: (team: Workforce) => Promise<unknown>;
  refreshWorkforceHistory: (id: string) => Promise<unknown>;
  restoreWorkforceVersion: (version: WorkforceVersion) => Promise<unknown>;
  setModelsError: Setter<string | undefined>;
};

export default function WorkforceEditor({
  status, learningDraftProposalId, swarmContext, setSwarmContext, swarmExternalAllowed, setSwarmExternalAllowed,
  swarmTasks, setSwarmTasks, swarmLimit, setSwarmLimit, swarmSubmitting, swarmTokenLimit, setSwarmTokenLimit,
  workforceName, setWorkforceName, workforceEditing, setWorkforceEditing, workforceSaving, workforce, workforceSimulation,
  workforceHistory, workforceVersionSelected, setWorkforceVersionSelected, workforceRestoring,
  startSwarm, previewWorkforce, saveWorkforce, refreshWorkforce, deleteWorkforce, refreshWorkforceHistory, restoreWorkforceVersion, setModelsError
}: Props) {
  const [knowledge, setKnowledge] = useState<WorkforceKnowledge>();
  const syntheticPreview = !status.connected && workforce.length === 0;
  const externalKnowledge = swarmExternalAllowed || swarmTasks.some((task) => !!task.connection_id);
  const knowledgeModelOverride = swarmTasks.some((task) => !!task.model?.trim());
  const liveAgentCount = workforce.reduce((count, team) => count + team.tasks.length, 0);
  const liveExternalCount = workforce.reduce((count, team) => count + team.tasks.filter((task) => !!task.connection_id).length, 0);
  return (<form className="council-form workforce-editor" onSubmit={(event) => {
    if (knowledge && (externalKnowledge || knowledgeModelOverride)) { event.preventDefault(); return; }
    startSwarm(event, knowledge); setKnowledge(undefined);
  }}>
  {syntheticPreview && <section className="workspace-preview" aria-label="Synthetic Workforce preview"><div className="workspace-preview-heading"><div><span className="eyebrow">Preview</span><strong>Specialist hierarchy</strong></div><span className="preview-badge">Synthetic data</span></div><p className="muted">A visual preview is shown while the local runtime is offline. It is not saved, executable or connected to any provider.</p><div className="workforce-hierarchy" aria-label="Synthetic specialist hierarchy"><article><strong>Coordinator</strong><small>Plans and routes work</small><div><span>Researcher</span><span>Writer</span><span>Reviewer</span></div></article></div></section>}
  {status.connected && workforce.length > 0 && <section className="workforce-live-summary" aria-label="Saved Workforce summary"><div className="workforce-live-metrics"><div><strong>{workforce.length}</strong><span>saved teams</span></div><div><strong>{liveAgentCount}</strong><span>specialists</span></div><div><strong>{liveExternalCount}</strong><span>external links</span></div></div><div className="workforce-live-hierarchy" aria-label="Saved Workforce hierarchy">{workforce.slice(0, 4).map((team) => <article key={team.id}><button type="button" onClick={() => { setSwarmTasks(team.tasks); setSwarmContext(team.shared_context); setWorkforceName(team.name); setWorkforceEditing(team); }}><strong>{team.name}</strong><small>{team.tasks.length} specialist{team.tasks.length === 1 ? "" : "s"} · revision {team.revision.slice(0, 8)}</small></button><div>{team.tasks.slice(0, 3).map((task) => <span key={`${team.id}-${task.agent_id ?? task.role}`}>{task.role}</span>)}</div></article>)}</div></section>}
  <h3>Run specialists</h3>
  {learningDraftProposalId && <p className="muted" role="status">An approved proposal is staged in this unsaved team draft. Review every instruction before saving; a save creates a versioned team change. No task has been run.</p>}
  <p className="muted">Runs are attributed to a stable agent identity and exact team revision only when the editor matches a saved team. Unsaved runs remain in general role history.</p>
  <p className="muted">Each specialist receives its own assignment. The shared limit counts provider attempts, including retries; it is not a token or spending limit. Existing provider and approval settings apply.</p>
  <section className="workforce-overview" aria-label="Workforce overview"><div><span className="eyebrow">Team workspace</span><strong>{workforceName.trim() || "Untitled team"}</strong><small>{swarmTasks.length} specialist{swarmTasks.length === 1 ? "" : "s"} · {swarmExternalAllowed ? "external review enabled" : "local-only by default"}</small></div><button type="button" className="secondary" onClick={() => setWorkforceEditing(undefined)}>New team</button></section>
  <details className="workforce-section" open><summary>Shared context and knowledge</summary><label>Shared context<textarea maxLength={4000} rows={3} value={swarmContext} onChange={(event) => setSwarmContext(event.target.value)} /></label>
  <WorkforceKnowledgeReview value={knowledge} onChange={setKnowledge} disabled={!status.connected || swarmSubmitting} external={externalKnowledge || knowledgeModelOverride} />
  <label><input type="checkbox" checked={swarmExternalAllowed} onChange={(event) => setSwarmExternalAllowed(event.target.checked)} /> Allow approved external specialists for this run</label>
  <p className="muted">External specialists receive their assignment and shared context after individual approval. Their internal tools, costs and cancellation are not controlled by OMNI-X. The shared allowance limits local admission estimates, not remote spending.</p>
  </details>
  <section className="workforce-section" aria-label="Specialist roster"><h4>Specialist roster</h4>
  {swarmTasks.map((item, index) => <div key={index}>
    <label>Role {index + 1}<input maxLength={100} value={item.role} onChange={(event) => { const value = event.target.value; setSwarmTasks((items) => items.map((entry, i) => i === index ? { ...entry, role: value } : entry)); }} /></label>
    <label>Assignment {index + 1}<textarea maxLength={10000} rows={2} value={item.prompt} onChange={(event) => { const value = event.target.value; setSwarmTasks((items) => items.map((entry, i) => i === index ? { ...entry, prompt: value } : entry)); }} /></label>
    <label>External connection ID (blank for native)<input value={item.connection_id ?? ""} onChange={(event) => { const value = event.target.value; setSwarmTasks((items) => items.map((entry, i) => i === index ? { ...entry, connection_id: value || undefined, allowed_tools: value ? [] : entry.allowed_tools } : entry)); }} /></label>
    <label>{item.connection_id ? "External agent model" : "Free OmniRoute model (optional)"}<input maxLength={200} value={item.model ?? ""} onChange={(event) => { const value = event.target.value; setSwarmTasks((items) => items.map((entry, i) => i === index ? { ...entry, model: value || undefined } : entry)); }} /></label>
    {!item.connection_id && <fieldset><legend>Allowed local tools</legend>{["read_file", "list_directory", "search_text", "write_file"].map((tool) => <label key={tool}><input type="checkbox" checked={(item.allowed_tools ?? []).includes(tool)} onChange={(event) => { const checked = event.target.checked; setSwarmTasks((items) => items.map((entry, i) => i === index ? { ...entry, allowed_tools: checked ? [...(entry.allowed_tools ?? []), tool] : (entry.allowed_tools ?? []).filter((name) => name !== tool) } : entry)); }} /> {tool}</label>)}</fieldset>}
    {swarmTasks.length > 1 && <button type="button" onClick={() => setSwarmTasks((items) => items.filter((_, i) => i !== index))}>Remove specialist</button>}
  </div>)}
  <button type="button" className="secondary" disabled={swarmTasks.length >= 3} onClick={() => setSwarmTasks((items) => [...items, { role: "Specialist", prompt: "" }])}>Add specialist</button></section>
  <details className="workforce-section"><summary>Execution limits</summary><label>Maximum provider attempts<input type="number" min={1} max={100} value={swarmLimit} onChange={(event) => setSwarmLimit(Number(event.target.value))} /></label>
  <label>Estimated token allowance<input type="number" min={1} max={10000000} value={swarmTokenLimit} onChange={(event) => setSwarmTokenLimit(Number(event.target.value))} /></label>
  <p className="muted">Token admission is estimated and may differ from provider-reported usage; it is not a billing cap.</p></details>
  <button type="button" disabled={!status.connected || !workforceName.trim() || swarmTasks.some((item) => !item.role.trim() || !item.prompt.trim())} onClick={() => void previewWorkforce()}>Simulate team plan</button>
  {workforceSimulation && <section className="candidate" aria-label="Workforce simulation">
    <strong>Simulation only · no agents started</strong><p className="muted">{workforceSimulation.policy.provider} · {workforceSimulation.policy.model} · {workforceSimulation.policy.mode} · tool policy: {workforceSimulation.policy.tool_policy}. Paid inference {workforceSimulation.policy.paid_inference_allowed ? "is configured as allowed; this simulation did not spend" : "is not authorised"}.</p>
    {workforceSimulation.agents?.map((agent) => <article key={agent.index}><strong>{agent.role}</strong><span>Model: {agent.model} · tools: {agent.tools.length ? agent.tools.join(", ") : "none listed"}</span><span>Approval: {agent.approval_condition || (agent.required_approval ? "required" : "none declared")} · possible file effects: {agent.possible_file_effects.join(", ") || "none declared"}</span>{agent.external_transfer && <span>{agent.external_transfer}</span>}{agent.configured_billing && <span>Connection billing label: {agent.configured_billing}; actual remote charges remain outside OMNI-X control.</span>}<small>{agent.risk}</small></article>)}
    <p>{workforceSimulation.shared_context_transfer}</p><p className="muted" role="status" aria-label={`Token usage: ${workforceSimulation.usage.tokens}. Cost: ${workforceSimulation.usage.cost}.`}>Token usage: {workforceSimulation.usage.tokens}. Cost: {workforceSimulation.usage.cost}.</p><p className="muted">{workforceSimulation.limitations.join(" ")}</p>
  </section>}
  <button type="submit" disabled={!status.connected || swarmSubmitting || (!!knowledge && (externalKnowledge || knowledgeModelOverride)) || !Number.isInteger(swarmLimit) || swarmLimit < 1 || swarmLimit > 100 || !Number.isInteger(swarmTokenLimit) || swarmTokenLimit < 1 || swarmTokenLimit > 10000000 || swarmTasks.some((item) => !item.role.trim() || !item.prompt.trim() || (item.connection_id && (!swarmExternalAllowed || !item.model?.trim())))}>{swarmSubmitting ? "Starting…" : "Start specialists"}</button>
  <label>Team name<input maxLength={100} value={workforceName} onChange={(event) => setWorkforceName(event.target.value)} /></label>
  {workforceEditing && <p className="muted">Editing {workforceEditing.name}. Update saves these changes to that team; saving as new leaves it intact.</p>}
  <button type="button" disabled={!status.connected || workforceSaving || !workforceName.trim() || swarmTasks.some((item) => !item.role.trim() || !item.prompt.trim())} onClick={() => void saveWorkforce(false)}>{workforceEditing ? "Save as new team" : "Save team"}</button>
  {workforceEditing && <button type="button" disabled={!status.connected || workforceSaving || !workforceName.trim() || swarmTasks.some((item) => !item.role.trim() || !item.prompt.trim())} onClick={() => void saveWorkforce(true)}>Update saved team</button>}
  <button type="button" disabled={!status.connected} onClick={() => void refreshWorkforce().catch((error) => setModelsError(String(error)))}>Load saved teams</button>
  {workforce.map((team) => <div key={team.id}><button type="button" onClick={() => { if (!window.confirm(`Load “${team.name}”? This replaces the current team editor contents.`)) return; setSwarmTasks(team.tasks); setSwarmContext(team.shared_context); setWorkforceName(team.name); setWorkforceEditing(team); }}>{team.name} · {team.tasks.length} specialists</button><button type="button" disabled={!status.connected} aria-label={`Delete ${team.name}`} onClick={() => void deleteWorkforce(team)}>Delete</button></div>)}
  {workforceEditing && <section className="candidate" aria-label="Workforce version history">
    <h3>Agent instruction history</h3>
    <p className="muted">Compare saved team configurations and restore an earlier version. Restoring creates a new revision; it does not rewind or delete history. Each version is a configuration snapshot, not proof that an agent performed better.</p>
    <button type="button" disabled={!status.connected} onClick={() => void refreshWorkforceHistory(workforceEditing.id).catch((error) => setModelsError(String(error)))}>Load version history</button>
    {workforceHistory?.team_id === workforceEditing.id && <>
      <p>{workforceHistory.versions.length} of {workforceHistory.limit} most recent versions · current {workforceHistory.current_revision.slice(0, 12)}</p>
      {workforceHistory.versions.map((version) => <article className="candidate" key={version.revision}><strong>{new Date(version.created * 1000).toLocaleString()} · {version.name}{version.current ? " · current" : ""}</strong><span>{version.tasks.length} specialist{version.tasks.length === 1 ? "" : "s"} · {version.tasks.map((task) => task.role).join(", ")}</span><button type="button" aria-label={`Compare Workforce revision ${version.revision}`} onClick={() => setWorkforceVersionSelected(version.revision)}>Compare version</button></article>)}
      {(() => { const version = workforceHistory.versions.find((item) => item.revision === workforceVersionSelected); return version ? <section aria-label="Workforce version comparison"><h4>Version comparison</h4><p>Selected {version.revision.slice(0, 12)} · {new Date(version.created * 1000).toLocaleString()}{version.current ? " · this is the current version" : ""}{version.learning_proposal_id ? ` · applied from approved proposal ${version.learning_proposal_id.slice(0, 8)}` : ""}</p><div className="learning-task-list"><article className="candidate"><strong>Selected version · {version.name}</strong>{version.tasks.map((task, index) => <div key={index}><strong>{task.role} · {task.model || "runtime default"}</strong><pre>{task.prompt}</pre><small>Tools: {task.allowed_tools?.join(", ") || "none declared"}</small></div>)}<p>Shared context</p><pre>{version.shared_context || "None"}</pre></article><article className="candidate"><strong>Current editor · {workforceName}</strong>{swarmTasks.map((task, index) => <div key={index}><strong>{task.role} · {task.model || "runtime default"}</strong><pre>{task.prompt}</pre><small>Tools: {task.allowed_tools?.join(", ") || "none declared"}</small></div>)}<p>Shared context</p><pre>{swarmContext || "None"}</pre></article></div>{!version.current && <button type="button" disabled={!status.connected || workforceRestoring} onClick={() => void restoreWorkforceVersion(version)}>{workforceRestoring ? "Restoring…" : "Restore selected Workforce version"}</button>}</section> : null; })()}
    </>}
  </section>}
</form>);
}
