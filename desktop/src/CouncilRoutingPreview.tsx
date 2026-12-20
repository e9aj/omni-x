import { invoke } from "@tauri-apps/api/core";
import { useRef, useState } from "react";
import { parseCouncilRoutingPreview, type CouncilRoutingPreviewResult } from "./council-routing-review";

export function CouncilRoutingPreview({ mode, models, validModels, connected, onAdopt }: {
  mode: string; models: string[]; validModels: boolean; connected: boolean; onAdopt: (value: string) => void;
}) {
  const [saved, setSaved] = useState<{ key: string; result: CouncilRoutingPreviewResult } | null>(null);
  const key = JSON.stringify([mode, models]);
  const currentKey = useRef(key);
  currentKey.current = key;
  const preview = saved?.key === key ? saved.result : null;
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ key: string; text: string } | null>(null);
  async function inspect() {
    if (!connected || !validModels || busy) return;
    const requestKey = key;
    setBusy(true); setSaved(null); setNotice(null);
    try {
      const result = await invoke("backend_council_preview", { mode, models });
      const parsed = parseCouncilRoutingPreview(result, mode);
      if (currentKey.current !== requestKey) return;
      setSaved({ key: requestKey, result: parsed });
      setNotice({ key: requestKey, text: "Local route preview ready. No provider request or task was started." });
    } catch {
      if (currentKey.current === requestKey) setNotice({ key: requestKey, text: "The local route preview was unavailable or the requested routes were not eligible. Check the mode and model IDs." });
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Review Council routing">
    <h3>Review model routing</h3>
    <p className="muted">Inspect the current local selection and saved availability probes before running. Automatic selection ranks availability, observed reliability and latency. Probes do not measure answer quality. Eligibility is checked again when you run.</p>
    <button type="button" disabled={!connected || !validModels || busy} onClick={() => void inspect()}>{busy ? "Checking local routing…" : "Preview routes locally"}</button>
    {notice?.key === key && <p role="status" aria-live="polite">{notice.text}</p>}
    {preview && <>
      <ol>{preview.routes.map((route) => <li key={route.provider + "/" + route.model}>
        {route.provider}/{route.model} · {route.probe === "untested" ? "no saved probe" : `saved probe ${route.probe}`}
        {route.probe_evidence && <small> · successes {route.probe_evidence.successes ?? "unknown"} · failures {route.probe_evidence.failures ?? "unknown"} · p95 {route.probe_evidence.p95_latency_ms === null ? "unknown" : `${route.probe_evidence.p95_latency_ms} ms`}</small>}
      </li>)}</ol>
      <button type="button" onClick={() => onAdopt(preview.routes.map((route) => route.model).join(", "))}>Use these model IDs in the form</button>
      <p className="muted">This fills the model group only. Review the form and choose Run Council separately.</p>
    </>}
  </section>;
}
