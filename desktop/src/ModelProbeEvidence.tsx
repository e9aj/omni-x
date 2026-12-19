export type LocalModelProbeEvidence = {
  available: boolean;
  tool_verified: boolean;
  successes: number | null;
  failures: number | null;
  p95_latency_ms: number | null;
  updated: number | null;
};

export function ModelProbeEvidence({ evidence }: { evidence?: LocalModelProbeEvidence | null }) {
  if (!evidence) return <small>No saved local probe evidence for this model.</small>;
  const date = evidence.updated === null ? null : new Date(evidence.updated * 1000);
  const checked = date && Number.isFinite(date.getTime()) ? date.toLocaleString() : "unknown";
  return <div className="model-probe-evidence">
    <small>Last saved probe · {evidence.available ? "available" : "unavailable"} · {checked}</small>
    <small>Successful probes {evidence.successes ?? "unknown"} · failed probes {evidence.failures ?? "unknown"} · p95 latency {evidence.p95_latency_ms === null ? "unknown" : `${Math.round(evidence.p95_latency_ms)} ms`}</small>
    <small>{evidence.tool_verified ? "Tool use was previously verified" : "Tool use has no saved verification"}. Historical evidence may predate a gateway change.</small>
  </div>;
}
