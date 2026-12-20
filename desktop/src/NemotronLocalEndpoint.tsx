import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

export default function NemotronLocalEndpoint({ onSaved }: { onSaved: () => void }) {
  const [saved, setSaved] = useState("");
  const [endpoint, setEndpoint] = useState("");
  const [message, setMessage] = useState("Loading the saved endpoint…");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    void invoke<{ nemotron_local_endpoint: string }>("backend_settings")
      .then((settings) => {
        if (!active) return;
        if (typeof settings.nemotron_local_endpoint !== "string") throw new Error("Endpoint setting is unavailable.");
        setSaved(settings.nemotron_local_endpoint);
        setEndpoint(settings.nemotron_local_endpoint);
        setMessage("Saving changes does not contact the service.");
      })
      .catch((error) => { if (active) setMessage(String(error)); });
    return () => { active = false; };
  }, []);

  return <section aria-label="Local Nemotron endpoint" className="provider-credential-manager">
    <h3>Local Nemotron endpoint</h3>
    <p className="muted">Enter a numeric loopback HTTP address with an explicit port and /v1. No API key is sent. The service may forward data or incur costs, so verify its identity, licence and configuration before use. Inference requires explicit paid-use authorisation in configuration. Catalogue review remains available. Tool calling and Strict Free are disabled.</p>
    <form onSubmit={(event) => {
      event.preventDefault();
      const reviewed = endpoint.trim();
      if (!/^http:\/\/(\[[0-9a-f:]+\]|[0-9.]+):[1-9][0-9]{0,4}\/v1$/.test(reviewed)) {
        setMessage("Use a numeric loopback HTTP address with an explicit port and /v1.");
        return;
      }
      if (!window.confirm(`Save ${reviewed} as the local Nemotron endpoint? Confirm you control the service and have reviewed its licence, forwarding and potential costs. Saving does not connect to it.`)) return;
      setBusy(true);
      void invoke<{ endpoint: string; saved: boolean; connected: boolean }>("backend_set_nemotron_local_endpoint", { endpoint: reviewed })
        .then((result) => {
          if (result.saved !== true || result.connected !== false || result.endpoint !== reviewed) throw new Error("The saved endpoint could not be confirmed.");
          setSaved(reviewed);
          setEndpoint(reviewed);
          setMessage("Endpoint saved. Choose Refresh models to check its catalogue.");
          onSaved();
        })
        .catch((error) => setMessage(String(error)))
        .finally(() => setBusy(false));
    }}>
      <label>Endpoint<input value={endpoint} onChange={(event) => setEndpoint(event.target.value)} maxLength={80} spellCheck={false} autoComplete="off" disabled={busy || !saved} placeholder="http://127.0.0.1:8000/v1" /></label>
      <button type="submit" disabled={busy || !saved || endpoint.trim() === saved}>Review and save endpoint</button>
      <button type="button" disabled={busy || !saved || endpoint === saved} onClick={() => setEndpoint(saved)}>Restore saved value</button>
    </form>
    <p role="status">{message}</p>
  </section>;
}
