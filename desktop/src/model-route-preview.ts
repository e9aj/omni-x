import type { LocalModelProbeEvidence } from "./ModelProbeEvidence";

const policies = ["hosted_disabled", "request_approval_required", "strict_free_blocked", "paid_authorisation_required", "local_policy_allows"] as const;
export type ModelRoutePolicy = typeof policies[number];
const toolProbes = ["unsupported", "unverified", "verified", "probe_rejected"] as const;
export type ToolProbe = typeof toolProbes[number];
type RouteIdentity = { provider: string; model: string; policy: ModelRoutePolicy };
export type ModelRoutePreview = { read_only: true; mode: string; truncated: boolean; routes: Array<{
  provider: string; model: string; policy: ModelRoutePolicy; probe: LocalModelProbeEvidence | null;
}>; tool_routes: Array<RouteIdentity & { tool_probe: ToolProbe }>;
  latency_recommendation?: { provider: string; model: string; probe_p95_ms: number; successful_probes: number; basis: "scoped_probe_reliability_then_p95" } | null;
  provider_last_success?: { provider: string; last_success_ms: number; updated: number } | null };

export function parseModelRoutePreview(value: unknown): ModelRoutePreview {
  if (!value || typeof value !== "object") throw new Error("Invalid routing preview");
  const preview = value as ModelRoutePreview;
  const number = (n: unknown) => n === null || (typeof n === "number" && Number.isFinite(n) && n >= 0);
  const identity = (route: RouteIdentity) => route && typeof route.provider === "string" && /^[a-z][a-z0-9-]{0,49}$/.test(route.provider) &&
    typeof route.model === "string" && !!route.model && route.model.length <= 200 && !/[\u0000-\u001f\u007f]/.test(route.model) && policies.includes(route.policy);
  const positive = (n: unknown) => typeof n === "number" && Number.isFinite(n) && n > 0;
  const recommendation = preview.latency_recommendation;
  const actual = preview.provider_last_success;
  if (preview.read_only !== true || !["FREE", "SMART", "PERFORMANCE"].includes(preview.mode) ||
      typeof preview.truncated !== "boolean" || !Array.isArray(preview.routes) || preview.routes.length > 5 ||
      preview.routes.some((route) => !identity(route) || (route.probe !== null && (!route.probe || typeof route.probe.available !== "boolean" ||
          typeof route.probe.tool_verified !== "boolean" || ![route.probe.successes, route.probe.failures, route.probe.p95_latency_ms, route.probe.updated].every(number)))) ||
      !Array.isArray(preview.tool_routes) || preview.tool_routes.length > 5 ||
      preview.tool_routes.some(route => !identity(route) || !toolProbes.includes(route.tool_probe)) ||
      recommendation != null && (recommendation.basis !== "scoped_probe_reliability_then_p95" ||
        !positive(recommendation.probe_p95_ms) || !Number.isInteger(recommendation.successful_probes) || recommendation.successful_probes < 3 ||
        !preview.routes.some(route => route.provider === recommendation.provider && route.model === recommendation.model && route.policy === "local_policy_allows")) ||
      actual != null && (typeof actual.provider !== "string" || !/^[a-z][a-z0-9-]{0,49}$/.test(actual.provider) ||
        !positive(actual.last_success_ms) || !positive(actual.updated))) {
    throw new Error("Invalid routing preview");
  }
  return preview;
}
