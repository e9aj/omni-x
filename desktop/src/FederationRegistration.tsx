import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { agentCatalogue, assertAgentAvailable, confirmAgentRegistration, matchingAgentRegistrations,
  prepareAgentRegistration, type AgentRegistration } from "./federation-registration";
import { COMPATIBILITY_REASONS, parseConnectionCompatibility, type ConnectionCompatibility } from "./connection-compatibility";

/** Registers local metadata only. Discovery and delegation remain separate actions. */
export default function FederationRegistration({ connected, onRegistered }: {
  connected: boolean; onRegistered: () => void;
}) {
  const [name, setName] = useState("");
  const [endpoint, setEndpoint] = useState("");
  const [auth, setAuth] = useState("none");
  const [review, setReview] = useState<AgentRegistration>();
  const [approved, setApproved] = useState(false);
  const [attempt, setAttempt] = useState<AgentRegistration>();
  const [savedId, setSavedId] = useState("");
  const [compatibility, setCompatibility] = useState<ConnectionCompatibility>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const locked = useRef(false);
  const live = useRef({ name, endpoint, auth, connected });
  live.current = { name, endpoint, auth, connected };

  function edit() { setReview(undefined); setApproved(false); setNotice(""); }
  function preview() {
    try { setReview(prepareAgentRegistration(name, endpoint, auth)); setApproved(false); setNotice(""); }
    catch (error) { setReview(undefined); setNotice(error instanceof Error ? error.message : "Invalid registration."); }
  }
  async function catalogue() {
    return agentCatalogue(await invoke<unknown>("backend_connections"));
  }
  async function register() {
    if (!review || !approved || !connected || locked.current || attempt) return;
    locked.current = true; setBusy(true); setNotice("");
    let requested = false;
    try {
      const entries = await catalogue();
      const current = live.current;
      if (!current.connected) throw new Error("The local runtime is disconnected.");
      const body = confirmAgentRegistration(review, current.name, current.endpoint, current.auth, entries);
      setAttempt(body); requested = true;
      const result = await invoke<{ id: string }>("backend_connection_save", { connection: { reviewed_agent_registration: body } });
      if (!result || typeof result.id !== "string" || !/^[a-f0-9-]{36}$/.test(result.id)) throw new Error("Registration response was invalid.");
      const matches = matchingAgentRegistrations(body, await catalogue());
      if (!matches.some(item => item.id === result.id)) throw new Error("Saved registration could not be verified.");
      setSavedId(result.id); setAttempt(undefined); setReview(undefined); setApproved(false);
      setName(""); setEndpoint(""); setAuth("none"); setCompatibility(undefined);
      setNotice("Local agent metadata saved and verified. No service was contacted.");
      onRegistered();
    } catch (error) {
      setReview(undefined); setApproved(false);
      setNotice(requested ? "Save outcome is unconfirmed. Check the local catalogue before any further attempt." :
        error instanceof Error ? error.message : "The local registration could not be checked.");
    } finally { locked.current = false; setBusy(false); }
  }
  async function checkAttempt() {
    if (!attempt || !connected || locked.current) return;
    locked.current = true; setBusy(true); setNotice("");
    try {
      const matches = matchingAgentRegistrations(attempt, await catalogue());
      if (matches.length !== 1) throw new Error("The exact saved registration could not be uniquely confirmed.");
      setSavedId(matches[0].id); setAttempt(undefined); setCompatibility(undefined);
      setNotice("Matching local metadata exists. Its creation origin is unconfirmed. No service was contacted.");
      onRegistered();
    } catch { setNotice("No unique match confirmed. Inspect the local catalogue before dismissing this uncertainty."); }
    finally { locked.current = false; setBusy(false); }
  }
  async function inspect() {
    if (!savedId || !connected || locked.current) return;
    locked.current = true; setBusy(true); setCompatibility(undefined); setNotice("");
    try {
      const result = await invoke<unknown>("backend_connection_compatibility", { id: savedId });
      setCompatibility(parseConnectionCompatibility(result, savedId));
    } catch { setNotice("Local compatibility could not be checked. No service was contacted."); }
    finally { locked.current = false; setBusy(false); }
  }
  return <section className="candidate" aria-label="Register a local A2A agent record">
    <h3>Review an external agent registration</h3>
    <p className="muted">Save discovery-only metadata locally. This does not contact the agent, bind credentials or authorise delegation. Any later discovery requires separate approval.</p>
    <label>Agent name<input maxLength={100} value={name} disabled={busy || !!attempt} onChange={event => { setName(event.target.value); edit(); }} /></label>
    <label>HTTPS Agent Card URL<input maxLength={2048} value={endpoint} disabled={busy || !!attempt} onChange={event => { setEndpoint(event.target.value); edit(); }} placeholder="https://example.com/.well-known/agent-card.json" /></label>
    <label>Declared authentication<select value={auth} disabled={busy || !!attempt} onChange={event => { setAuth(event.target.value); edit(); }}>
      <option value="none">None</option><option value="bearer">Bearer (credential bound separately)</option></select></label>
    <p className="muted">Do not include secrets in the name or URL. The URL is stored locally.</p>
    <button type="button" disabled={!connected || busy || !!attempt || !name.trim() || !endpoint.trim()} onClick={preview}>Preview local registration</button>
    {review && <div>
      <pre className="skill-file-preview">{JSON.stringify(review, null, 2)}</pre>
      <label className="checkbox-row"><input type="checkbox" checked={approved} disabled={busy} onChange={event => setApproved(event.target.checked)} /> I approve saving this exact local metadata.</label>
      <button type="button" disabled={!connected || busy || !approved} onClick={() => void register()}>Save reviewed registration</button>
      <button type="button" disabled={busy} onClick={edit}>Discard preview</button>
    </div>}
    {attempt && <div role="status"><p>Registration outcome for {attempt.name} is unconfirmed.</p>
      <button type="button" disabled={!connected || busy} onClick={() => void checkAttempt()}>Check local catalogue</button>
      <button type="button" disabled={busy} onClick={() => {
        if (window.confirm("Have you checked the local catalogue? Dismissing does not undo a saved registration.")) {
          setAttempt(undefined); setNotice("Uncertainty dismissed. No retry was made.");
        }
      }}>Dismiss after checking</button></div>}
    {savedId && <div><p>Local connection ID · {savedId}</p>
      <button type="button" disabled={!connected || busy} onClick={() => void inspect()}>Inspect local compatibility</button>
      {compatibility && <ul>{(["discover", "infer", "delegate"] as const).map(action => <li key={action}>
        {action} · {compatibility.operations[action].state.replaceAll("_", " ")} · {COMPATIBILITY_REASONS[compatibility.operations[action].reason]}
      </li>)}</ul>}</div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
