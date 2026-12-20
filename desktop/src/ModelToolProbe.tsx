import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type ProbeResult = { model: string; available: boolean; tool_verified: boolean; input_tokens: number | null; output_tokens: number | null; latency_ms: number; error?: string };

export default function ModelToolProbe({ model, scope, gateway, connected, onComplete }: { model: string; scope: string; gateway: string; connected: boolean; onComplete: () => void }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function check() {
    if (!connected || busy || !window.confirm(`Run one synthetic tool capability probe for ${model} via ${gateway}? OMNI-X will refresh the gateway's free catalogue and send a short request capped at 64 output tokens. The gateway may consume free quota. No returned tool is executed.`)) return;
    setBusy(true); setMessage("");
    try {
      const { probe } = await invoke<{ probe: ProbeResult }>("backend_model_tool_probe", { model, scope, confirmed: true });
      if (probe.model !== model) throw new Error("Unexpected probe identity");
      const usage = probe.input_tokens === null || probe.output_tokens === null ? "token usage not reported" : `${probe.input_tokens} input / ${probe.output_tokens} output tokens`;
      setMessage(probe.tool_verified ? `Tool probe passed · ${usage} · ${probe.latency_ms} ms` : probe.error ?? "Tool probe did not verify this model.");
      onComplete();
    } catch { setMessage("The probe could not run. Check Strict Free settings and the gateway catalogue."); }
    finally { setBusy(false); }
  }
  return <div><button type="button" disabled={!connected || busy} onClick={() => void check()}>{busy ? "Probing…" : "Verify tool calling"}</button><p role="status">{message}</p></div>;
}
