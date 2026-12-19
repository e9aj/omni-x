export const COMPATIBILITY_REASONS = {
  revoked: "Connection has been revoked",
  model_connection: "Model connections cannot delegate to agents",
  agent_connection: "Agent connections cannot perform model inference",
  permission_missing: "Required permission is missing",
  transport_configuration: "Endpoint, authentication or billing declaration is unsupported by this transport",
  managed_policy_required: "Managed connection policy is required",
  paid_mode_required: "Non-FREE mode and a positive authorised paid setting are required",
  discovery_only: "Discovery Only policy blocks inference",
  delegation_policy_required: "External Delegation policy is required",
  bearer_https_required: "Delegation requires HTTPS and scoped bearer authentication",
  nonfree_mode_required: "Strict Free mode blocks external delegation",
  protocol_unsupported: "This protocol has no supported execution transport here",
  local_prerequisites_met: "Local configuration permits requesting approval",
} as const;

export type CompatibilityReason = keyof typeof COMPATIBILITY_REASONS;
type Operation = { state: "approval_required" | "blocked" | "unsupported"; reason: CompatibilityReason };
export type ConnectionCompatibility = { connection_id: string; operations: Record<"discover" | "infer" | "delegate", Operation>;
  credential_checked: false; remote_verified: false; approval_granted: false };

export function parseConnectionCompatibility(raw: unknown, id: string): ConnectionCompatibility {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid compatibility review.");
  const result = raw as ConnectionCompatibility;
  if (result.connection_id !== id || result.credential_checked !== false || result.remote_verified !== false ||
      result.approval_granted !== false || !result.operations || typeof result.operations !== "object" ||
      Object.keys(result.operations).sort().join(",") !== "delegate,discover,infer") throw new Error("Invalid compatibility review.");
  for (const operation of Object.values(result.operations)) {
    if (!operation || !["approval_required", "blocked", "unsupported"].includes(operation.state) ||
        !Object.hasOwn(COMPATIBILITY_REASONS, operation.reason) ||
        (operation.state === "approval_required") !== (operation.reason === "local_prerequisites_met")) {
      throw new Error("Invalid compatibility review.");
    }
  }
  return result;
}
