import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseModelRoutePreview, type ModelRoutePolicy, type ModelRoutePreview, type ToolProbe } from "./model-route-preview";

const labels: Record<ModelRoutePolicy, string> = {
  hosted_disabled: "Hosted inference disabled", request_approval_required: "Request approval required",
  strict_free_blocked: "Blocked by Strict Free", paid_authorisation_required: "Paid use not authorised",
  local_policy_allows: "Permitted by saved local policy",
};
const toolLabels: Record<ToolProbe, string> = {
  unsupported: "Tool calling disabled for this route", unverified: "No saved tool verification",
  verified: "Saved tool probe passed", probe_rejected: "Saved probe does not verify tool calling",
};

export default function ModelRoutingPreview({ connected }: { connected: boolean }) {
  const [preview, setPreview] = useState<ModelRoutePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function inspect() {
    if (!connected || busy) return;
    setBusy(true); setError(""); setPreview(null);
    try {
      const result = await invoke<{ preview: unknown }>("backend_model_routing_preview");
      setPreview(parseModelRoutePreview(result.preview));
    } catch { setError("The saved routing preview could not be read."); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Saved text routing preview">
    <h3>Text routing preview</h3>
    <p className="muted">Inspect the saved route order locally. This does not contact a provider or verify current pricing, credentials or tool support. Policy is checked again at execution.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void inspect()}>{busy ? "Checking…" : "Preview saved routes"}</button>
    {error && <p role="status">{error}</p>}
    {preview && <div role="status"><p>Saved mode · {preview.mode}</p>
      {preview.latency_recommendation && <p>Local advisory · {preview.latency_recommendation.provider}/{preview.latency_recommendation.model}
        {" "}· probe p95 {Math.round(preview.latency_recommendation.probe_p95_ms)} ms · {preview.latency_recommendation.successful_probes} successful probes.
        {" "}Ranked by saved probe reliability, then latency. Dispatch order remains unchanged.</p>}
      {preview.provider_last_success && <p>Last successful provider request · {preview.provider_last_success.provider}
        {" "}· {Math.round(preview.provider_last_success.last_success_ms)} ms · {new Date(preview.provider_last_success.updated * 1000).toLocaleString()}.
        {" "}Provider-wide measurement; model identity is unavailable.</p>}
      {preview.routes.length ? <ol>{preview.routes.map((route) => <li key={`${route.provider}/${route.model}`}>
        {route.provider}/{route.model} · {labels[route.policy]}
        {route.probe && <small> · saved probe {route.probe.available ? "available" : "unavailable"} · p95 {route.probe.p95_latency_ms ?? "unknown"}{route.probe.p95_latency_ms === null ? "" : " ms"}</small>}
      </li>)}</ol> : <p>No eligible saved routes remain.</p>}
      {preview.truncated && <p>Only the first five routes are shown.</p>}
      <h4>Tool-request route order</h4>
      <p className="muted">Tool requests require a saved successful tool probe. These results do not grant tool permissions or verify a live model.</p>
      {preview.tool_routes.length ? <ol>{preview.tool_routes.map(route => <li key={`${route.provider}/${route.model}`}>
        {route.provider}/{route.model} · {toolLabels[route.tool_probe]} · {labels[route.policy]}
      </li>)}</ol> : <p>No saved tool-request routes remain.</p>}
    </div>}
  </section>;
}
