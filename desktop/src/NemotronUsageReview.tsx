import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

export default function NemotronUsageReview({ endpoint, model, disabled, onSaved }: {
  endpoint: string; model: string; disabled: boolean; onSaved: () => void;
}) {
  const [saved, setSaved] = useState<boolean | null>(null);
  const [selected, setSelected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("Loading local usage setting…");
  useEffect(() => {
    let active = true;
    void invoke<{ nemotron_local_endpoint: string; nemotron_local_alias: string; nemotron_local_usage_enabled: unknown }>("backend_settings")
      .then((settings) => {
        if (settings.nemotron_local_endpoint !== endpoint ||
            (settings.nemotron_local_alias || "nvidia/nemotron-3-ultra-550b-a55b") !== model ||
            typeof settings.nemotron_local_usage_enabled !== "boolean") throw new Error("The saved local model setting changed. Reload endpoint settings.");
        if (active) { setSaved(settings.nemotron_local_usage_enabled); setSelected(settings.nemotron_local_usage_enabled); setMessage("Review changes before saving."); }
      }).catch((error) => { if (active) setMessage(String(error)); });
    return () => { active = false; };
  }, [endpoint, model]);
  return <section aria-label="Local Nemotron streaming usage">
    <h4>Streaming usage reporting</h4>
    <p className="muted">Optionally request the final token usage chunk from this exact local vLLM service. Other compatible services may reject this option. Failed requests are not retried automatically.</p>
    <form onSubmit={(event) => {
      event.preventDefault();
      if (disabled || busy || saved === null || saved === selected) return;
      if (!window.confirm(`Save streaming usage ${selected ? "on" : "off"} for ${model} at ${endpoint}? Saving makes no service request.`)) return;
      setBusy(true);
      void invoke<{ endpoint: string; model: string; enabled: boolean; saved: boolean; connected: boolean }>("backend_set_nemotron_local_usage", { endpoint, model, enabled: selected, confirmed: true })
        .then((result) => {
          if (result.endpoint !== endpoint || result.model !== model || result.enabled !== selected || result.saved !== true || result.connected !== false) throw new Error("The saved usage setting could not be confirmed.");
          setSaved(selected); setMessage("Usage setting saved locally. No service request was made."); onSaved();
        }).catch((error) => { setSaved(null); setMessage(`${String(error)} Reload endpoint settings before retrying.`); })
        .finally(() => setBusy(false));
    }}>
      <label><input type="checkbox" checked={selected} disabled={disabled || busy || saved === null} onChange={(event) => setSelected(event.target.checked)} /> Request final streaming token usage</label>
      <button type="submit" disabled={disabled || busy || saved === null || selected === saved}>Review and save usage setting</button>
      <button type="button" disabled={busy || saved === null || selected === saved} onClick={() => { if (saved !== null) setSelected(saved); }}>Restore saved setting</button>
    </form>
    <p role="status">{message}</p>
  </section>;
}
