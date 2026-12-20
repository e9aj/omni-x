import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import NemotronCatalogueCandidates from "./NemotronCatalogueCandidates";
import NemotronThinkingReview from "./NemotronThinkingReview";
import NemotronUsageReview from "./NemotronUsageReview";

export default function NemotronLocalEndpoint({ onSaved }: { onSaved: () => void }) {
  const [saved, setSaved] = useState("");
  const [endpoint, setEndpoint] = useState("");
  const [savedAlias, setSavedAlias] = useState("");
  const [alias, setAlias] = useState("");
  const [message, setMessage] = useState("Loading the saved endpoint…");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    void invoke<{ nemotron_local_endpoint: string; nemotron_local_alias: string }>("backend_settings")
      .then((settings) => {
        if (!active) return;
        if (typeof settings.nemotron_local_endpoint !== "string" || typeof settings.nemotron_local_alias !== "string") throw new Error("Endpoint setting is unavailable.");
        setSaved(settings.nemotron_local_endpoint);
        setEndpoint(settings.nemotron_local_endpoint);
        setSavedAlias(settings.nemotron_local_alias);
        setAlias(settings.nemotron_local_alias);
        setMessage("Saving changes does not contact the service.");
      })
      .catch((error) => { if (active) setMessage(String(error)); });
    return () => { active = false; };
  }, []);

  return <section aria-label="Local Nemotron endpoint" className="provider-credential-manager">
    <h3>Local Nemotron endpoint</h3>
    <p className="muted">Enter a numeric loopback HTTP address with an explicit port and /v1. No API key is sent. The service may forward data or incur costs, so verify its identity, licence and configuration before use. Inference requires explicit paid-use authorisation in configuration. Tool calling and Strict Free are disabled.</p>
    <form onSubmit={(event) => {
      event.preventDefault();
      const reviewed = endpoint.trim();
      if (!/^http:\/\/(\[[0-9a-f:]+\]|[0-9.]+):[1-9][0-9]{0,4}\/v1$/.test(reviewed)) {
        setMessage("Use a numeric loopback HTTP address with an explicit port and /v1.");
        return;
      }
      if (!window.confirm(`Save ${reviewed} as the local Nemotron endpoint? Changing the endpoint clears the saved alias. Confirm you control the service and have reviewed its licence, forwarding and potential costs. Saving does not connect to it.`)) return;
      setBusy(true);
      void invoke<{ endpoint: string; saved: boolean; connected: boolean }>("backend_set_nemotron_local_endpoint", { endpoint: reviewed })
        .then((result) => {
          if (result.saved !== true || result.connected !== false || result.endpoint !== reviewed) throw new Error("The saved endpoint could not be confirmed.");
          if (reviewed !== saved) { setSavedAlias(""); setAlias(""); }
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
    <NemotronCatalogueCandidates endpoint={saved} disabled={busy || !saved || endpoint.trim() !== saved} onChoose={(id) => {
      setAlias(id === "nvidia/nemotron-3-ultra-550b-a55b" ? "" : id);
      setMessage("Model ID copied to the unsaved binding editor. Review the service identity before saving.");
    }} />
    <form onSubmit={(event) => {
      event.preventDefault();
      const reviewed = alias.trim();
      if (reviewed && (!/^[A-Za-z0-9][A-Za-z0-9._/:-]{0,199}$/.test(reviewed) || reviewed.includes("..") || reviewed.includes("//") || /[/:]$/.test(reviewed))) {
        setMessage("Enter the exact advertised model ID, without spaces or URL syntax.");
        return;
      }
      if (!window.confirm(reviewed ? `Declare that ${reviewed} at ${saved} serves Nemotron 3 Ultra? OMNI-X cannot verify model identity. Saving does not connect to the service.` : `Remove the alias at ${saved} and use the canonical model ID?`)) return;
      setBusy(true);
      void invoke<{ endpoint: string; alias: string; saved: boolean; connected: boolean }>("backend_set_nemotron_local_endpoint", { endpoint: saved, alias: reviewed, confirmed: true })
        .then((result) => {
          if (result.saved !== true || result.connected !== false || result.endpoint !== saved || result.alias !== reviewed) throw new Error("The saved alias could not be confirmed.");
          setSavedAlias(reviewed);
          setAlias(reviewed);
          setMessage("Model binding saved. Identity remains owner-declared and unverified. Choose Refresh models to check the catalogue.");
          onSaved();
        })
        .catch((error) => setMessage(String(error)))
        .finally(() => setBusy(false));
    }}>
      <p className="muted">If your local service advertises a different ID, you may declare it as Ultra for this endpoint. Identity remains unverified. Leave blank to use the canonical ID.</p>
      <label>Advertised model ID<input value={alias} onChange={(event) => setAlias(event.target.value)} maxLength={200} spellCheck={false} autoComplete="off" disabled={busy || !saved || endpoint.trim() !== saved} /></label>
      <button type="submit" disabled={busy || !saved || endpoint.trim() !== saved || alias.trim() === savedAlias}>Review and save model binding</button>
      <button type="button" disabled={busy || alias === savedAlias} onClick={() => setAlias(savedAlias)}>Restore saved binding</button>
    </form>
    {saved && <NemotronThinkingReview key={`${saved}:${savedAlias}`} endpoint={saved}
      model={savedAlias || "nvidia/nemotron-3-ultra-550b-a55b"}
      disabled={busy || endpoint.trim() !== saved || alias.trim() !== savedAlias} onSaved={onSaved} />}
    {saved && <NemotronUsageReview key={`usage:${saved}:${savedAlias}`} endpoint={saved}
      model={savedAlias || "nvidia/nemotron-3-ultra-550b-a55b"}
      disabled={busy || endpoint.trim() !== saved || alias.trim() !== savedAlias} onSaved={onSaved} />}
    <p role="status">{message}</p>
  </section>;
}
