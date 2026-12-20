export const NEMOTRON_ULTRA = "nvidia/nemotron-3-ultra-550b-a55b";

export type NemotronReadiness = {
  route: "nvidia" | "nemotron-local";
  status: "blocked" | "review_required";
  checks: Array<{ label: string; detail: string }>;
};

/** Mirror only the prerequisites visible in saved settings. The backend remains authoritative. */
export function reviewNemotronReadiness(value: unknown, expected: string): NemotronReadiness {
  if ((expected !== "nvidia" && expected !== "nemotron-local") || !value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("Saved Nemotron settings are unavailable.");
  }
  const settings = value as Record<string, unknown>;
  if (settings.provider !== expected || typeof settings.mode !== "string" ||
      !["FREE", "SMART", "PERFORMANCE"].includes(settings.mode) || typeof settings.allow_paid !== "boolean" ||
      settings.model !== NEMOTRON_ULTRA) throw new Error("Saved model settings changed or could not be validated. Refresh the model screen.");
  const checks: NemotronReadiness["checks"] = [];
  if (expected === "nvidia") {
    checks.push({ label: "Hosted inference blocked", detail: "OMNI-X cannot verify account pricing or enforce a hosted spend cap. Catalogue access does not authorise inference." });
    if (settings.mode === "FREE") checks.push({ label: "Strict Free blocked", detail: "The hosted trial has no verified zero-cost admission." });
    return { route: expected, status: "blocked", checks };
  }
  const endpoint = settings.nemotron_local_endpoint;
  const alias = settings.nemotron_local_alias;
  const thinking = settings.nemotron_local_thinking;
  const usage = settings.nemotron_local_usage_enabled;
  if (typeof endpoint !== "string" || !validLoopbackEndpoint(endpoint) || typeof alias !== "string" ||
      typeof thinking !== "string" || !["default", "on", "off"].includes(thinking) || typeof usage !== "boolean" ||
      (alias !== "" && (!/^[A-Za-z0-9][A-Za-z0-9._/:-]{0,199}$/.test(alias) || alias.includes("..") || alias.includes("//") || /[/:]$/.test(alias)))) {
    throw new Error("Saved local endpoint or model binding could not be validated.");
  }
  checks.push({ label: "Saved endpoint", detail: endpoint });
  checks.push({ label: "Requested model ID", detail: alias || NEMOTRON_ULTRA });
  checks.push({ label: "Saved thinking preference", detail: thinking === "default" ? "Service default" : `Explicitly ${thinking}` });
  checks.push({ label: "Streaming usage", detail: usage ? "Final usage chunk requested; service support remains unverified." : "Final usage chunk not requested; token usage may be unavailable." });
  checks.push({ label: "Identity and cost unverified", detail: "A loopback address and model name do not prove model identity, forwarding behaviour or cost." });
  checks.push({ label: "Text only", detail: "Tool calling is disabled for this route. The service catalogue and actual request admission are checked separately at execution." });
  const blocked = settings.mode === "FREE" || settings.allow_paid !== true;
  if (settings.mode === "FREE") checks.push({ label: "Strict Free blocked", detail: "Local service zero-cost eligibility is unverified." });
  else if (!settings.allow_paid) checks.push({ label: "Paid use not authorised", detail: "Local inference requires explicit paid-use authorisation because the service may forward requests." });
  else checks.push({ label: "Saved paid-use setting enabled", detail: "This setting alone does not verify the service, model catalogue or final request admission." });
  return { route: expected, status: blocked ? "blocked" : "review_required", checks };
}

function validLoopbackEndpoint(value: string): boolean {
  const match = /^http:\/\/(\[::1\]|[0-9.]+):([1-9][0-9]{0,4})\/v1$/.exec(value);
  if (!match || Number(match[2]) > 65535) return false;
  if (match[1] === "[::1]") return true;
  const octets = match[1].split(".");
  return octets.length === 4 && octets[0] === "127" && octets.every(part =>
    /^(0|[1-9][0-9]{0,2})$/.test(part) && Number(part) <= 255);
}
