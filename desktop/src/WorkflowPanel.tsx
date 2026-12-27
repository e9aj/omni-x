import { lazy, Suspense, type Dispatch, type SetStateAction } from "react";
import type { SimulationReport } from "./WorkforceEditor";
import type { ReviewedDescriptionDraft } from "./workflow-description-review";
import { workflowDefinition, type WorkflowNode, type WorkflowItem, type WorkflowRun } from "./workflow-definition";

const WorkflowTextPreview = lazy(() => import("./WorkflowTextPreview").then((module) => ({ default: module.WorkflowTextPreview })));

type WorkflowPanelProps = {
  status: { connected: boolean };
  workflowDescription: string;
  workflowDescriptionReview: ReviewedDescriptionDraft | null;
  workflowDrafting: boolean;
  workflowFromTask: boolean;
  workflowName: string;
  workflowNodes: WorkflowNode[];
  selectedStep: WorkflowNode | undefined;
  selectedStepIndex: number;
  selectedWorkflowId: string | null;
  selectedWorkflowNode: string;
  workflowPreview: SimulationReport | undefined;
  workflowReady: boolean;
  workflowCancelling: Record<string, boolean>;
  workflowRuns: Record<string, WorkflowRun[]>;
  workflows: WorkflowItem[];
  setSelectedWorkflowNode: Dispatch<SetStateAction<string>>;
  setWorkflowDescriptionReview: Dispatch<SetStateAction<ReviewedDescriptionDraft | null>>;
  setWorkflowName: Dispatch<SetStateAction<string>>;
  setWorkflowNodes: Dispatch<SetStateAction<WorkflowNode[]>>;
  onDescriptionChange: (value: string) => void;
  addWorkflowNode: () => void;
  cancelWorkflow: (runId: string, workflowId: string) => Promise<void>;
  draftWorkflowFromDescription: () => Promise<void>;
  loadWorkflowDefinition: (workflow: WorkflowItem) => void;
  loadWorkflowRuns: (id: string) => Promise<void>;
  previewWorkflow: () => Promise<void>;
  runWorkflow: (id: string) => Promise<void>;
  saveWorkflow: (asNew?: boolean) => Promise<void>;
  scheduleWorkflow: (id: string) => Promise<void>;
  stageWorkflowSkillDraft: (workflowId: string) => Promise<void>;
  useDescriptionWorkflowDraft: () => Promise<void>;
};

export default function WorkflowPanel(props: WorkflowPanelProps) {
  const { status, workflowDescription, workflowDescriptionReview, workflowDrafting, workflowFromTask,
    workflowName, workflowNodes, selectedStep, selectedStepIndex, selectedWorkflowId, selectedWorkflowNode,
    workflowPreview, workflowReady, workflowCancelling, workflowRuns, workflows, setSelectedWorkflowNode,
    setWorkflowDescriptionReview, setWorkflowName, setWorkflowNodes, onDescriptionChange, addWorkflowNode,
    cancelWorkflow, draftWorkflowFromDescription, loadWorkflowDefinition, loadWorkflowRuns, previewWorkflow,
    runWorkflow, saveWorkflow, scheduleWorkflow, stageWorkflowSkillDraft, useDescriptionWorkflowDraft } = props;
  const syntheticPreview = !status.connected && workflowNodes.length === 0;
  return (
          <section className="panel panel-workflows">
            <p className="eyebrow">Repeatable work</p>
            <h2>Workflow builder</h2>
            <p className="muted">
              Arrange steps, then save, run or schedule your workflow. Actions
              remain subject to your permissions and approvals.
            </p>
            <section className="workflow-natural-draft" aria-label="Create a workflow draft from instructions">
              <label>Describe workflow steps, one instruction per line<textarea aria-label="Workflow instructions" rows={4} maxLength={10_000} value={workflowDescription} onChange={(event) => onDescriptionChange(event.target.value)} placeholder="1. Review the project brief\n2. Draft a concise status update" /></label>
              <p className="muted">Plain lines become agent instructions. For local text use <code>Local text: "hello"</code>, <code>Trim previous output</code>, <code>Uppercase previous output</code>, <code>Lowercase previous output</code> or <code>Replace "old" with "new" in previous output</code>. Text commands use the preceding result. Earlier outputs are not passed to later agents automatically. Review makes no inference, saves nothing and starts no task.</p>
              <button type="button" disabled={!status.connected || workflowDrafting || !workflowDescription.trim()} onClick={() => void draftWorkflowFromDescription()}>{workflowDrafting ? "Preparing draft review…" : "Review workflow draft"}</button>
              {workflowDescriptionReview && <section className="candidate" aria-label="Review instruction workflow draft"><strong>Exact local instruction draft · {workflowDescriptionReview.definition.nodes.length} sequential steps</strong><ol>{workflowDescriptionReview.definition.nodes.map((node) => <li key={node.id}><strong>{node.id} · {node.action === "text" ? "Local text" : "Agent"}</strong><pre className="document-preview">{node.action === "agent" ? node.payload.prompt : JSON.stringify(node.payload, null, 2)}</pre></li>)}</ol><p className="muted">No workflow has been saved or run. The current editor remains unchanged until you choose Use. Review each instruction and remove sensitive details before saving. Simulate permissions before running.</p><button type="button" onClick={useDescriptionWorkflowDraft}>Use reviewed steps in editor</button><button type="button" onClick={() => setWorkflowDescriptionReview(null)}>Discard draft review</button></section>}
            </section>
            {workflowFromTask && <p className="muted" role="status">This draft contains the original task instruction and any local text steps you selected; it is not a learned procedure. Review and remove sensitive details before saving. Results and task-specific permissions are not copied; workflow settings and approvals apply when it runs.</p>}
            <label>
              Workflow name{" "}
              <input
                value={workflowName}
                onChange={(event) => setWorkflowName(event.target.value)}
              />
            </label>
            {selectedWorkflowId && <p className="muted" role="status">Editing a saved workflow. Saving updates this workflow and preserves its run history.</p>}
            <div className="canvas-toolbar">
              <div><button disabled={workflowNodes.length >= 100} onClick={addWorkflowNode}>Add step</button><button disabled={!status.connected} onClick={() => void previewWorkflow()}>Preview order</button><button disabled={!status.connected || !workflowReady} onClick={() => void saveWorkflow()}>{selectedWorkflowId ? "Save workflow changes" : "Save workflow"}</button>{selectedWorkflowId && <button disabled={!status.connected || !workflowReady} onClick={() => void saveWorkflow(true)}>Save as new workflow</button>}</div>
              <span>Select a step to edit it; drag or use arrow keys to move it</span>
            </div>
            {!workflowReady && <p className="muted">Give the workflow a name and provide an instruction for each step before saving.</p>}
            {workflowPreview && <section className="candidate" role="status" aria-label="Workflow simulation"><strong>Simulation only · no workflow started</strong><p className="muted">{workflowPreview.policy.provider} · {workflowPreview.policy.model} · {workflowPreview.policy.mode} · tool policy: {workflowPreview.policy.tool_policy} · paid inference {workflowPreview.policy.paid_inference_allowed ? "configured as allowed" : "not authorised"}; this simulation did not spend.</p>{workflowPreview.stages?.map((stage, index) => <p key={index}>Stage {index + 1}: {stage.join(", ")}</p>)}{workflowPreview.steps?.map((step) => <article key={step.id}><strong>{step.id} · {step.action}</strong><span>{step.assigned_agent ? `Agent: ${step.assigned_agent} · ` : ""}Model: {step.model || "provider/runtime default"} · tools: {step.tools.join(", ") || "none declared"}</span>{step.ignored_model_override && <small>Any model override on this native workflow step is ignored; the current runtime default is used.</small>}<span>Approval: {step.approval_condition || (step.required_approval ? "required" : "none declared")} · possible file effects: {step.possible_file_effects.join(", ") || "none declared"}</span>{step.external_transfer && <span>{step.external_transfer}</span>}{step.configured_billing && <span>Connection billing label: {step.configured_billing}; remote charges remain outside OMNI-X control. Binding: {step.external_connection_available ? "available" : "unavailable or not authorised"}.</span>}{step.blocked_tools?.map((tool) => <small key={tool}>Blocked: {tool}</small>)}<small>{step.risk}</small></article>)}{workflowPreview.unavailable_actions?.length ? <p>Unavailable actions: {workflowPreview.unavailable_actions.join(", ")}</p> : null}<p className="muted" role="status" aria-label={`Token usage: ${workflowPreview.usage.tokens}. Cost: ${workflowPreview.usage.cost}.`}>Token usage: {workflowPreview.usage.tokens}. Cost: {workflowPreview.usage.cost}.</p>{workflowPreview.limitations.map((item) => <p className="muted" key={item}>{item}</p>)}</section>}
            {syntheticPreview && <section className="workspace-preview" aria-label="Synthetic workflow preview"><div className="workspace-preview-heading"><div><span className="eyebrow">Preview</span><strong>Connected workflow canvas</strong></div><span className="preview-badge">Synthetic data</span></div><p className="muted">A non-executable preview illustrates the node flow while the local runtime is offline.</p><div className="workflow-preview-flow"><span>Capture brief</span><i>→</i><span>Draft update</span><i>→</i><span>Review</span></div></section>}
            {workflowNodes.length > 0 && workflowNodes.every((node) => node.action === "text") &&
              <Suspense fallback={<p role="status">Loading local text preview…</p>}>
                <WorkflowTextPreview key={JSON.stringify(workflowDefinition(workflowNodes))} definition={workflowDefinition(workflowNodes)} connected={status.connected} />
              </Suspense>}
            <div className="workflow-workbench">
            <div className="workflow-canvas">
              {workflowNodes.map((node) => (
                <article
                  className={`candidate workflow-node${selectedWorkflowNode === node.id ? " active" : ""}`}
                  draggable
                  tabIndex={0}
                  aria-label={`${node.id}, use arrow keys to move`}
                  key={node.id}
                  onClick={() => setSelectedWorkflowNode(node.id)}
                  onFocus={() => setSelectedWorkflowNode(node.id)}
                  style={{ left: node.x, top: node.y }}
                  onKeyDown={(event) => {
                    if (event.target !== event.currentTarget) return;
                    const delta: Record<string, [number, number]> = { ArrowLeft: [-20, 0], ArrowRight: [20, 0], ArrowUp: [0, -20], ArrowDown: [0, 20] };
                    const move = delta[event.key];
                    if (!move) return;
                    event.preventDefault();
                    setWorkflowNodes((items) => items.map((item) => item.id === node.id ? { ...item, x: Math.max(0, item.x + move[0]), y: Math.max(0, item.y + move[1]) } : item));
                  }}
                  onDragEnd={(event) => {
                    const rect =
                      event.currentTarget.parentElement?.getBoundingClientRect();
                    if (rect)
                      setWorkflowNodes((items) =>
                        items.map((item) =>
                          item.id === node.id
                            ? {
                                ...item,
                                x: Math.max(0, event.clientX - rect.left - 60),
                                y: Math.max(0, event.clientY - rect.top - 30),
                              }
                            : item,
                        ),
                      );
                  }}
                >
                  <button
                    type="button"
                    className="workflow-node-select"
                    aria-pressed={selectedWorkflowNode === node.id}
                    aria-label={`Select ${node.id}`}
                    onClick={() => setSelectedWorkflowNode(node.id)}
                  >{node.id}</button>
                  <select
                    aria-label={`Action for ${node.id}`}
                    value={node.action}
                    onChange={(event) => {
                      const action = event.target.value;
                      setWorkflowNodes((items) =>
                        items.map((item) =>
                          item.id === node.id
                            ? { ...item, action }
                            : item,
                        ),
                      );
                    }}
                  >
                    <option value="agent">Agent</option>
                    <option value="text">Local text</option>
                    <option value="external_agent">External agent</option>
                    <option value="integration" disabled>Integration unavailable</option>
                    <option value="approval">Approval</option>
                  </select>
                </article>
              ))}
            </div>
            {selectedStep && <aside className="workflow-inspector" aria-label="Selected step settings">
              <h3>{selectedStep.id}</h3>
              {selectedStep.action === "external_agent" && <>
                <p className="muted">Sends only the instruction below. The external runtime controls its tools, spending and cancellation; each execution requires approval. Prior step outputs are not sent automatically.</p>
                <label>Connection ID<input value={selectedStep.payload?.connection_id ?? ""} onChange={(event) => { const value = event.target.value; setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, payload: { ...item.payload, connection_id: value } } : item)); }} /></label>
                <label>Agent model<input value={selectedStep.payload?.model ?? ""} onChange={(event) => { const value = event.target.value; setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, payload: { ...item.payload, model: value } } : item)); }} /></label>
              </>}
              {selectedStep.action === "text" && <>
                <p className="muted">This step runs locally without an AI call. A previous result is used only when explicitly selected below.</p>
                <label>Operation<select value={selectedStep.payload?.operation ?? "literal"} onChange={(event) => { const value = event.target.value; setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, payload: { ...item.payload, operation: value } } : item)); }}>
                  <option value="literal">Keep text</option><option value="trim">Trim whitespace</option><option value="uppercase">Uppercase</option><option value="lowercase">Lowercase</option><option value="replace">Replace text</option>
                </select></label>
                <label>Input<select value={selectedStep.payload?.source_step ?? ""} onChange={(event) => { const value = event.target.value; setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, payload: { ...item.payload, source_step: value || undefined } } : item)); }}>
                  <option value="">Text entered here</option>
                  {selectedStep.depends_on[0] && <option value={selectedStep.depends_on[0]}>Text result of {selectedStep.depends_on[0]}</option>}
                </select></label>
                {!selectedStep.payload?.source_step && <label>Input text<textarea rows={5} maxLength={10000} value={selectedStep.payload?.text ?? ""} onChange={(event) => { const value = event.target.value; setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, payload: { ...item.payload, text: value } } : item)); }} /></label>}
                {selectedStep.payload?.operation === "replace" && <><label>Find<input maxLength={10000} value={selectedStep.payload?.find ?? ""} onChange={(event) => { const value = event.target.value; setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, payload: { ...item.payload, find: value } } : item)); }} /></label><label>Replace with<input maxLength={10000} value={selectedStep.payload?.replace ?? ""} onChange={(event) => { const value = event.target.value; setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, payload: { ...item.payload, replace: value } } : item)); }} /></label></>}
              </>}
              {selectedStep.action !== "text" && <label>{selectedStep.action === "approval" ? "Approval request" : "Agent instruction"}
                <textarea aria-label={`${selectedStep.action === "approval" ? "Approval request" : "Agent instruction"} for ${selectedStep.id}`} rows={5} maxLength={100000} value={selectedStep.action === "approval" ? selectedStep.payload?.action ?? "" : selectedStep.payload?.prompt ?? ""}
                  onChange={(event) => {
                    const value = event.target.value;
                    setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, payload: { ...item.payload, [item.action === "approval" ? "action" : "prompt"]: value } } : item));
                  }} />
              </label>}
              <label>Run after
                <select value={selectedStep.depends_on[0] ?? ""} onChange={(event) => {
                  const prerequisite = event.target.value;
                  setWorkflowNodes((items) => items.map((item) => item.id === selectedStep.id ? { ...item, depends_on: prerequisite ? [prerequisite] : [], payload: item.payload?.source_step && item.payload.source_step !== prerequisite ? { ...item.payload, source_step: undefined } : item.payload } : item));
                }}>
                  <option value="">No prerequisite</option>
                  {workflowNodes.slice(0, selectedStepIndex).map((node) => <option key={node.id} value={node.id}>{node.id}</option>)}
                </select>
              </label>
              <button disabled={workflowNodes.length === 1} onClick={() => {
                const remaining = workflowNodes.filter((node) => node.id !== selectedStep.id);
                setWorkflowNodes(remaining.map((node) => ({ ...node, depends_on: node.depends_on.filter((id) => id !== selectedStep.id), payload: node.payload?.source_step === selectedStep.id ? { ...node.payload, source_step: undefined } : node.payload })));
                setSelectedWorkflowNode(remaining[0]?.id ?? "");
              }}>Remove step</button>
            </aside>}
            </div>
            <h3>Saved workflows</h3>
            {workflows.map((workflow) => (
              <article className="candidate" key={workflow.id} aria-label={`Saved workflow ${workflow.id}: ${workflow.name}`}>
                <strong>{workflow.name}</strong>
                <span>{workflow.definition.nodes.length} steps</span>
                <button aria-label={`Edit workflow ${workflow.id}`} onClick={() => loadWorkflowDefinition(workflow)}>Edit</button><button aria-label={`Run workflow ${workflow.id}`} disabled={!status.connected} onClick={() => void runWorkflow(workflow.id)}>Run workflow</button><button aria-label={`Schedule workflow ${workflow.id}`} disabled={!status.connected} onClick={() => void scheduleWorkflow(workflow.id)}>Schedule</button><button aria-label={`Refresh workflow history ${workflow.id}`} disabled={!status.connected} onClick={() => void loadWorkflowRuns(workflow.id)}>Refresh history</button><button type="button" aria-label={`Prepare skill candidate from workflow ${workflow.id}`} disabled={!status.connected} onClick={() => void stageWorkflowSkillDraft(workflow.id)}>Prepare skill candidate</button>
                {(workflowRuns[workflow.id] ?? []).map((run) => <span key={run.id}><small aria-label={`Workflow run ${run.id}: ${workflowCancelling[run.id] ? "stopping" : run.state}`}>{workflowCancelling[run.id] ? "stopping" : run.state}{run.error ? ` · ${run.error}` : ""}</small>{run.state === "running" && <button aria-label={`Stop workflow run ${run.id}${workflowCancelling[run.id] ? ": Stopping" : ""}`} disabled={!status.connected || Boolean(workflowCancelling[run.id])} onClick={() => void cancelWorkflow(run.id, workflow.id)}>{workflowCancelling[run.id] ? "Stopping" : "Stop"}</button>}{run.result && <details><summary>View step results</summary><pre>{JSON.stringify(run.result, null, 2)}</pre></details>}</span>)}
              </article>
            ))}
          </section>
  );
}
