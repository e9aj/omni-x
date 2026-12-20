import type { LocalModelProbeEvidence } from "./ModelProbeEvidence";

const policies = ["hosted_disabled", "request_approval_required", "strict_free_blocked", "paid_authorisation_required", "local_policy_allows"] as const;
export type ModelRoutePolicy = typeof policies[number];
export type ModelRoutePreview = { read_only: true; mode: string; truncated: boolean; routes: Array<{
  provider: string; model: string; policy: ModelRoutePolicy; probe: LocalModelProbeEvidence | null;
}> };

export function parseModelRoutePreview(value: unknown): ModelRoutePreview {
  if (!value || typeof value !== "object") throw new Error("Invalid routing preview");
  const preview = value as ModelRoutePreview;
  const number = (n: unknown) => n === null || (typeof n === "number" && Number.isFinite(n) && n >= 0);
  if (preview.read_only !== true || !["FREE", "SMART", "PERFORMANCE"].includes(preview.mode) ||
      typeof preview.truncated !== "boolean" || !Array.isArray(preview.routes) || preview.routes.length > 5 ||
      preview.routes.some((route) => !route || typeof route.provider !== "string" || !/^[a-z][a-z0-9-]{0,49}$/.test(route.provider) ||
        typeof route.model !== "string" || !route.model || route.model.length > 200 || /[\u0000-\u001f\u007f]/.test(route.model) ||
        !policies.includes(route.policy) || (route.probe !== null && (!route.probe || typeof route.probe.available !== "boolean" ||
          typeof route.probe.tool_verified !== "boolean" || ![route.probe.successes, route.probe.failures, route.probe.p95_latency_ms, route.probe.updated].every(number))))) {
    throw new Error("Invalid routing preview");
  }
  return preview;
}
