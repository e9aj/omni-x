import { useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireWorkflowFailureEvidence, sameWorkflowFailureEvidence, type WorkflowFailureEvidence } from "./workflow-proactive-evidence";

type Suggestion = { event_id: number; run_id: string; workflow_id: string; revision: string; kind: "workflow_failure"; draft: string };
type State = { enabled: boolean; suggestions: Suggestion[]; next_before: number | null };

const id = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9-]{36}$/.test(value);
const cursor = (value: unknown): value is number => Number.isSafeInteger(value) && Number(value) > 0;
export function validWorkflowSuggestion(item: Suggestion): boolean {
  return !!item && cursor(item.event_id) && id(item.run_id) && id(item.workflow_id) &&
    typeof item.revision === "string" && /^[a-f0-9]{64}$/.test(item.revision) && item.kind === "workflow_failure" &&
    typeof item.draft === "string" && item.draft.length > 0 && item.draft.length <= 2000;
}
export function validWorkflowState(value: State): boolean {
  return !!value && typeof value.enabled === "boolean" && Array.isArray(value.suggestions) && value.suggestions.length <= 20 &&
    (value.enabled || value.suggestions.length === 0) && value.suggestions.every((item, index) =>
      validWorkflowSuggestion(item) && (!index || value.suggestions[index - 1].event_id > item.event_id)) &&
    (value.next_before === null || cursor(value.next_before));
}
export function sameWorkflowSuggestion(a: Suggestion, b: Suggestion): boolean {
  return validWorkflowSuggestion(a) && validWorkflowSuggestion(b) && a.event_id === b.event_id &&
    a.run_id === b.run_id && a.workflow_id === b.workflow_id && a.revision === b.revision && a.draft === b.draft;
}

export default function WorkflowProactiveAssistance({ onStage }: { onStage: (draft: string) => boolean }) {
  const [state, setState] = useState<State | null>(null);
  const [dismissed, setDismissed] = useState<State | null>(null);
  const [selected, setSelected] = useState<Suggestion | null>(null);
  const [evidence, setEvidence] = useState<WorkflowFailureEvidence | null>(null);
  const [draft, setDraft] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const before = useRef<number | null>(null);
  const call = (requestBody: object) => invoke<State>("backend_proactive_assistance", { requestBody });
  const refresh = useCallback(async () => {
    const ticket = ++generation.current;
    try {
      const result = await invoke<State>("backend_proactive_assistance", { requestBody: { action: "workflow_list", before: before.current } });
      if (!validWorkflowState(result)) throw new Error("Invalid workflow suggestion response.");
      if (ticket === generation.current) { setState(result); if (!result.enabled) setDismissed(null); }
    } catch {
      if (ticket === generation.current) { setState(null); setSelected(null); setEvidence(null); setConsent(false); setNotice("Workflow suggestions are unavailable."); }
    }
  }, []);
  useEffect(() => {
    void refresh();
    const changed = () => void refresh();
    window.addEventListener("omnix-proactive-changed", changed);
    return () => { ++generation.current; window.removeEventListener("omnix-proactive-changed", changed); };
  }, [refresh]);
  useEffect(() => {
    if (!state?.enabled) return;
    const timer = window.setInterval(() => void refresh(), 30_000);
    return () => window.clearInterval(timer);
  }, [state?.enabled, refresh]);

  async function change(requestBody: object) {
    if (busy) return;
    ++generation.current; setBusy(true); setNotice("");
    try {
      const result = await call(requestBody);
      if (!validWorkflowState(result)) throw new Error("Invalid workflow suggestion response.");
      before.current = null; setState(result); setDismissed(null); setSelected(null); setEvidence(null); setDraft(""); setConsent(false);
      window.dispatchEvent(new Event("omnix-proactive-changed"));
      setNotice("Workflow suggestion settings updated.");
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  async function showDismissed(cursorBefore: number | null) {
    if (busy) return;
    const ticket = ++generation.current; setBusy(true); setNotice("");
    try {
      const result = await call({ action: "workflow_dismissed", before: cursorBefore });
      if (!validWorkflowState(result)) throw new Error("Invalid dismissed suggestions.");
      if (ticket === generation.current) setDismissed(result);
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  async function select(item: Suggestion) {
    if (busy) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice(""); setSelected(null); setEvidence(null); setConsent(false);
    try {
      const result = await invoke<{ suggestion: Suggestion; evidence: unknown }>("backend_proactive_assistance", {
        requestBody: { action: "workflow_review", event_id: item.event_id },
      });
      if (!sameWorkflowSuggestion(result.suggestion, item)) throw new Error("The workflow suggestion changed. Refresh and review again.");
      const checked = requireWorkflowFailureEvidence(result.evidence, item);
      if (ticket !== generation.current) return;
      setSelected(item); setEvidence(checked); setDraft(item.draft);
    } catch (error) { setNotice(String(error)); void refresh(); }
    finally { setBusy(false); }
  }
  async function stage() {
    if (busy || !selected || !evidence || !consent || !draft.trim() || draft.length > 2000) return;
    const ticket = ++generation.current; setBusy(true); setNotice("");
    try {
      const result = await invoke<{ suggestion: Suggestion; evidence: unknown }>("backend_proactive_assistance", {
        requestBody: { action: "workflow_review", event_id: selected.event_id },
      });
      if (!sameWorkflowSuggestion(result.suggestion, selected)) throw new Error("The workflow suggestion changed. Refresh and review again.");
      const checked = requireWorkflowFailureEvidence(result.evidence, selected);
      if (!sameWorkflowFailureEvidence(checked, evidence) || ticket !== generation.current) throw new Error("Saved evidence changed. Refresh and review again.");
      if (!onStage(draft.trim())) throw new Error("Chat has an active or queued draft, or the draft is too long.");
      setSelected(null); setEvidence(null); setDraft(""); setConsent(false);
      setNotice("Reviewed text added to the unsent Chat draft.");
    } catch (error) { setNotice(String(error)); setSelected(null); setEvidence(null); setConsent(false); void refresh(); }
    finally { setBusy(false); }
  }
  function label(item: Suggestion) {
    return <p>Saved workflow <code>{item.workflow_id}</code> · failed run <code>{item.run_id}</code></p>;
  }
  function page(next: number | null) {
    before.current = next; setSelected(null); setEvidence(null); setDraft(""); setConsent(false); void refresh();
  }
  return <section className="candidate" aria-label="Failed workflow suggestions">
    <h4>Saved workflow failures</h4>
    <p className="muted">Opt in separately for future failed runs of unchanged saved workflows. Suggestions contain identifiers only, with no workflow text, results or error details. Nothing reruns automatically.</p>
    {state ? <>
      <label><input type="checkbox" checked={state.enabled} disabled={busy} onChange={(event) => void change({ action: "workflow_consent", enabled: event.target.checked })} /> Suggest reviews for future failed workflow runs</label>
      {state.enabled && <>
        {!state.suggestions.length && <p className="muted">No current workflow suggestions on this page.</p>}
        {state.suggestions.map((item) => <article className="candidate" key={item.event_id}>
          {label(item)}
          <button type="button" disabled={busy} onClick={() => void select(item)}>Review workflow draft</button>
          <button type="button" disabled={busy} onClick={() => void change({ action: "workflow_dismiss", event_id: item.event_id })}>Dismiss workflow suggestion</button>
        </article>)}
        {state.next_before && <button type="button" disabled={busy} onClick={() => page(state.next_before)}>Older workflow suggestions</button>}
        {before.current && <button type="button" disabled={busy} onClick={() => page(null)}>Newest workflow suggestions</button>}
        <button type="button" disabled={busy} onClick={() => void showDismissed(null)}>Review dismissed workflow suggestions</button>
        {dismissed && <section aria-label="Dismissed workflow suggestions">
          {!dismissed.suggestions.length && <p>No current dismissed suggestions on this page.</p>}
          {dismissed.suggestions.map((item) => <article className="candidate" key={item.event_id}>{label(item)}
            <button type="button" disabled={busy} onClick={() => void change({ action: "workflow_restore", event_id: item.event_id })}>Restore for review</button></article>)}
          {dismissed.next_before && <button type="button" disabled={busy} onClick={() => void showDismissed(dismissed.next_before)}>Older dismissed workflows</button>}
        </section>}
        {selected && evidence && state.suggestions.some((item) => sameWorkflowSuggestion(item, selected)) && <fieldset disabled={busy}>
          <legend>Review unsent workflow draft</legend>
          <p>Saved run: {new Date(evidence.started * 1000).toLocaleString()} to {new Date(evidence.finished * 1000).toLocaleString()}.</p>
          <p>Saved plan: {evidence.planned_steps} steps, {evidence.dependency_links} dependency links. Agent {evidence.actions.agent}, external agent {evidence.actions.external_agent}, integration {evidence.actions.integration}, approval {evidence.actions.approval}, text {evidence.actions.text}.</p>
          <p className="muted">These counts describe the plan. They do not identify which steps ran or failed. No prompts, results or error details are included.</p>
          <label>Editable Chat draft<textarea maxLength={2000} value={draft} onChange={(event) => { setDraft(event.target.value); setConsent(false); }} /></label>
          <label><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I reviewed this text and intend to append it to the unsent Chat draft.</label>
          <button type="button" disabled={!consent || !draft.trim()} onClick={() => void stage()}>Add reviewed workflow text to Chat</button>
          <button type="button" onClick={() => { setSelected(null); setEvidence(null); setDraft(""); setConsent(false); }}>Cancel review</button>
        </fieldset>}
      </>}
    </> : <p className="muted">Workflow suggestion status unavailable.</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
