import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Thinking = "default" | "on" | "off";
const isThinking = (value: unknown): value is Thinking => value === "default" || value === "on" || value === "off";

export default function NemotronThinkingReview({ endpoint, model, disabled, onSaved }: {
  endpoint: string; model: string; disabled: boolean; onSaved: () => void;
}) {
  const [saved, setSaved] = useState<Thinking | null>(null);
  const [selection, setSelection] = useState<Thinking>("default");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("Loading local thinking setting…");
  useEffect(() => {
    let active = true;
    void invoke<{ nemotron_local_endpoint: string; nemotron_local_alias: string; nemotron_local_thinking: unknown }>("backend_settings")
      .then((settings) => {
        const advertised = settings.nemotron_local_alias || "nvidia/nemotron-3-ultra-550b-a55b";
        if (settings.nemotron_local_endpoint !== endpoint || advertised !== model || !isThinking(settings.nemotron_local_thinking)) {
          throw new Error("The saved local model setting changed. Reload the endpoint settings.");
        }
        if (active) { setSaved(settings.nemotron_local_thinking); setSelection(settings.nemotron_local_thinking); setMessage("Review changes before saving."); }
      }).catch((error) => { if (active) setMessage(String(error)); });
    return () => { active = false; };
  }, [endpoint, model]);
  return <section aria-label="Local Nemotron thinking control">
    <h4>Local thinking control</h4>
    <p className="muted">Optionally send vLLM’s enable_thinking setting to this exact endpoint and model. Server default omits it. Support depends on the service. This can change resource use and latency. Reasoning traces are not displayed.</p>
    <form onSubmit={(event) => {
      event.preventDefault();
      if (disabled || busy || saved === null || selection === saved) return;
      if (!window.confirm(`Save thinking setting “${selection}” for ${model} at ${endpoint}? The service may not support it and resource use may change. Saving sends no request.`)) return;
      setBusy(true);
      void invoke<{ endpoint: string; model: string; thinking: unknown; saved: boolean; connected: boolean }>("backend_set_nemotron_local_thinking", { endpoint, model, thinking: selection, confirmed: true })
        .then((result) => {
          if (result.endpoint !== endpoint || result.model !== model || result.thinking !== selection || result.saved !== true || result.connected !== false) throw new Error("The saved thinking setting could not be confirmed.");
          setSaved(selection);
          setMessage("Thinking setting saved locally. No service request was made.");
          onSaved();
        }).catch((error) => { setSaved(null); setMessage(`${String(error)} Reload endpoint settings before retrying.`); })
        .finally(() => setBusy(false));
    }}>
      <label>Thinking setting<select value={selection} disabled={disabled || busy || saved === null} onChange={(event) => { if (isThinking(event.target.value)) setSelection(event.target.value); }}>
        <option value="default">Server default</option><option value="on">Enable thinking</option><option value="off">Disable thinking</option>
      </select></label>
      <button type="submit" disabled={disabled || busy || saved === null || selection === saved}>Review and save thinking setting</button>
      <button type="button" disabled={busy || saved === null || selection === saved} onClick={() => { if (saved !== null) setSelection(saved); }}>Restore saved setting</button>
    </form>
    <p role="status">{message}</p>
  </section>;
}
