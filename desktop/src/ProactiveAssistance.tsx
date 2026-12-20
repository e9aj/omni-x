import { useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import WorkflowProactiveAssistance from "./WorkflowProactiveAssistance";

type Suggestion = { event_id: number; goal_id: string; milestone: number; kind: "allowance" | "restart" | "rejection"; draft: string };
type LocalState = { enabled: boolean; restart_enabled: boolean; rejection_enabled: boolean; suggestions: Suggestion[]; next_before?: number | null };

function validState(value: LocalState): boolean {
  return !!value && typeof value.enabled === "boolean" && typeof value.restart_enabled === "boolean" && typeof value.rejection_enabled === "boolean" && Array.isArray(value.suggestions) && value.suggestions.length <= 20 &&
    (value.next_before === undefined || value.next_before === null ||
      (Number.isSafeInteger(value.next_before) && value.next_before > 0 && value.suggestions.length === 20 &&
        value.next_before === value.suggestions[19].event_id)) &&
    value.suggestions.every((item) => Number.isSafeInteger(item.event_id) && item.event_id > 0 &&
      /^[a-f0-9-]{36}$/.test(item.goal_id) && Number.isSafeInteger(item.milestone) && item.milestone > 0 && item.milestone <= 10 &&
      (item.kind === "allowance" ? value.enabled : item.kind === "restart" ? value.restart_enabled : item.kind === "rejection" && value.rejection_enabled) &&
      typeof item.draft === "string" && item.draft.length > 0 && item.draft.length <= 2000);
}

export default function ProactiveAssistance({ compact = false, onOpen, onStage }: {
  compact?: boolean; onOpen: () => void; onStage: (draft: string) => boolean;
}) {
  const [state, setState] = useState<LocalState | null>(null);
  const [dismissed, setDismissed] = useState<LocalState | null>(null);
  const [selected, setSelected] = useState<Suggestion | null>(null);
  const [draft, setDraft] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const pageBefore = useRef<number | null>(null);
  const call = (requestBody: object) => invoke<LocalState>("backend_proactive_assistance", { requestBody });
  const refresh = useCallback(async () => {
    const ticket = ++generation.current;
    try {
      const result = await invoke<LocalState>("backend_proactive_assistance", { requestBody: { action: "list", before: pageBefore.current } });
      if (!validState(result)) throw new Error("Invalid local suggestion response.");
      if (ticket === generation.current) { setState(result); if (!result.enabled && !result.restart_enabled && !result.rejection_enabled) setDismissed(null); setNotice(""); }
    } catch (error) {
      if (ticket === generation.current) { setState(null); setNotice(String(error)); }
    }
  }, []);
  useEffect(() => {
    void refresh();
    const changed = () => void refresh();
    window.addEventListener("omnix-proactive-changed", changed);
    return () => { ++generation.current; window.removeEventListener("omnix-proactive-changed", changed); };
  }, [refresh]);
  useEffect(() => {
    if (!state?.enabled && !state?.restart_enabled && !state?.rejection_enabled) return;
    const timer = window.setInterval(() => void refresh(), 30_000);
    return () => window.clearInterval(timer);
  }, [state?.enabled, state?.restart_enabled, state?.rejection_enabled, refresh]);

  async function change(requestBody: object) {
    if (busy) return;
    ++generation.current; setBusy(true); setNotice("");
    try {
      const result = await call(requestBody);
      if (!validState(result)) throw new Error("Invalid local suggestion response.");
      pageBefore.current = null;
      setState(result); setDismissed(null); setSelected(null); setDraft(""); setConfirmed(false);
      window.dispatchEvent(new Event("omnix-proactive-changed"));
      setNotice("Local assistance settings or suggestion updated.");
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  async function stage() {
    if (busy || !selected || !confirmed || !draft.trim() || draft.length > 2000) return;
    ++generation.current; setBusy(true); setNotice("");
    try {
      const result = await invoke<{ suggestion: Suggestion }>("backend_proactive_assistance", {
        requestBody: { action: "review", event_id: selected.event_id },
      });
      if (!validState({ enabled: true, restart_enabled: true, rejection_enabled: true, suggestions: [result.suggestion] }) || result.suggestion.event_id !== selected.event_id ||
          result.suggestion.goal_id !== selected.goal_id || result.suggestion.kind !== selected.kind ||
          result.suggestion.milestone !== selected.milestone || result.suggestion.draft !== selected.draft) throw new Error("Suggestion changed. Refresh and review again.");
      if (!onStage(draft.trim())) throw new Error("Chat has an active or queued draft, or the draft is too long. Nothing was added.");
      setSelected(null); setDraft(""); setConfirmed(false);
    } catch (error) { setNotice(String(error)); setConfirmed(false); }
    finally { setBusy(false); }
  }

  function showActivePage(before: number | null) {
    pageBefore.current = before;
    setSelected(null); setDraft(""); setConfirmed(false);
    void refresh();
  }

  async function showDismissed(before: number | null = null) {
    if (busy) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("");
    try {
      const result = await call({ action: "dismissed", before });
      if (!validState(result) || (result.next_before !== null &&
          (!Number.isSafeInteger(result.next_before) || (result.next_before ?? 0) <= 0 ||
           result.suggestions.length !== 20 || result.next_before !== result.suggestions[19].event_id))) {
        throw new Error("Invalid local suggestion response.");
      }
      if (ticket === generation.current) setDismissed(result);
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }

  if (compact) return <section aria-label="Local suggestions">
    <button type="button" onClick={onOpen}>Local suggestions{state?.enabled || state?.restart_enabled || state?.rejection_enabled ? ` · Goal ${state.suggestions.length}${state.next_before ? "+" : ""}` : ""}</button>
  </section>;
  return <section className="candidate" aria-label="Local proactive assistance">
    <h3>Local proactive assistance</h3>
    <p className="muted">Choose which future local Goal events can suggest a review. Nothing runs or goes to a provider automatically.</p>
    {state ? <>
      <label><input type="checkbox" checked={state.enabled} disabled={busy} onChange={(event) => void change({ action: "consent", enabled: event.target.checked })} /> Suggest reviews for future allowance events</label>
      <label><input type="checkbox" checked={state.restart_enabled} disabled={busy} onChange={(event) => void change({ action: "restart_consent", enabled: event.target.checked })} /> Suggest reviews for future interrupted Goals</label>
      <label><input type="checkbox" checked={state.rejection_enabled} disabled={busy} onChange={(event) => void change({ action: "rejection_consent", enabled: event.target.checked })} /> Suggest reviews for future rejected milestones</label>
      {(state.enabled || state.restart_enabled || state.rejection_enabled) && !state.suggestions.length && <p className="muted">No current suggestions.</p>}
      {(state.enabled || state.restart_enabled || state.rejection_enabled) && state.next_before && <button type="button" disabled={busy} onClick={() => showActivePage(state.next_before!)}>Older suggestions</button>}
      {(state.enabled || state.restart_enabled || state.rejection_enabled) && pageBefore.current && <button type="button" disabled={busy} onClick={() => showActivePage(null)}>Newest suggestions</button>}
      {(state.enabled || state.restart_enabled || state.rejection_enabled) && <button type="button" disabled={busy} onClick={() => void showDismissed()}>Review dismissed suggestions</button>}
      {(state.enabled || state.restart_enabled || state.rejection_enabled) && dismissed && <section aria-label="Dismissed local suggestions">
        {!dismissed.suggestions.length && <p className="muted">No current dismissed suggestions.</p>}
        {dismissed.suggestions.map((item) => <article className="candidate" key={item.event_id}>
          <p>Goal <code>{item.goal_id}</code> paused at milestone {item.milestone} · {item.kind === "restart" ? "interrupted process" : item.kind === "rejection" ? "milestone rejected" : "allowance exhausted"}.</p>
          <button type="button" disabled={busy} onClick={() => void change({ action: "restore", event_id: item.event_id })}>Restore suggestion for review</button>
        </article>)}
        {dismissed.next_before && <button type="button" disabled={busy} onClick={() => void showDismissed(dismissed.next_before!)}>Older dismissed suggestions</button>}
      </section>}
      {state.suggestions.map((item) => <article className="candidate" key={item.event_id}>
        <p>Goal <code>{item.goal_id}</code> paused at milestone {item.milestone} · {item.kind === "restart" ? "interrupted process" : item.kind === "rejection" ? "milestone rejected" : "allowance exhausted"}.</p>
        <button type="button" disabled={busy} onClick={() => { setSelected(item); setDraft(item.draft); setConfirmed(false); setNotice(""); }}>Review suggested draft</button>
        <button type="button" disabled={busy} onClick={() => void change({ action: "dismiss", event_id: item.event_id })}>Dismiss this event</button>
      </article>)}
      {selected && state.suggestions.some((item) => item.event_id === selected.event_id) && <fieldset disabled={busy}>
        <legend>Review unsent draft</legend>
        <label>Editable Chat draft<textarea value={draft} maxLength={2000} rows={5} onChange={(event) => { setDraft(event.target.value); setConfirmed(false); }} /></label>
        <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed this text. Append it to the current Chat draft without sending.</label>
        <button type="button" disabled={!confirmed || !draft.trim()} onClick={() => void stage()}>Add reviewed text to Chat draft</button>
        <button type="button" onClick={() => { setSelected(null); setDraft(""); setConfirmed(false); }}>Cancel draft review</button>
      </fieldset>}
    </> : <p className="muted">Local assistance status is unavailable.</p>}
    {notice && <p role="status">{notice}</p>}
    <WorkflowProactiveAssistance onStage={onStage} />
  </section>;
}
