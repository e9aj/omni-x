import { invoke } from "@tauri-apps/api/core";
import { useState } from "react";
import { parseCouncilRoutingPreview, type CouncilRoutingPreviewResult } from "./council-routing-review";

export function CouncilRoutingPreview({ mode, models, validModels, connected, onAdopt }: {
  mode: string; models: string[]; validModels: boolean; connected: boolean; onAdopt: (value: string) => void;
}) {
  const [preview, setPreview] = useState<CouncilRoutingPreviewResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function inspect() {
    if (!connected || !validModels || busy) return;
    setBusy(true); setPreview(null); setNotice("");
    try {
      const result = await invoke("backend_council_preview", { mode, models });
      setPreview(parseCouncilRoutingPreview(result, mode));
      setNotice("Local route preview ready. No provider request or task was started.");
    } catch {
      setNotice("The local route preview was unavailable or the requested routes were not eligible. Check the mode and model IDs.");
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Review Council routing">
    <h3>Review model routing</h3>
    <p className="muted">Inspect the current local selection and saved availability probes before running. Probes do not measure answer quality. Eligibility is checked again when you run.</p>
    <button type="button" disabled={!connected || !validModels || busy} onClick={() => void inspect()}>{busy ? "Checking local routing…" : "Preview routes locally"}</button>
    {notice && <p role="status" aria-live="polite">{notice}</p>}
    {preview && <>
      <ol>{preview.routes.map((route) => <li key={route.provider + "/" + route.model}>
        {route.provider}/{route.model} · {route.probe === "untested" ? "no saved probe" : `saved probe ${route.probe}`}
      </li>)}</ol>
      <button type="button" onClick={() => onAdopt(preview.routes.map((route) => route.model).join(", "))}>Use these model IDs in the form</button>
      <p className="muted">This fills the model group only. Review the form and choose Run Council separately.</p>
    </>}
  </section>;
}
