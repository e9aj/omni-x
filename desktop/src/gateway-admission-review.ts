export const gatewayAdmissionStatuses = [
  "unavailable", "authentication_required", "no_selection", "not_listed",
  "ambiguous", "zero_price_unverified", "advertised_free",
] as const;

export type GatewayAdmissionStatus = typeof gatewayAdmissionStatuses[number];
export type GatewayAdmission = {
  selected: string;
  savedFree: boolean;
  status: GatewayAdmissionStatus;
  alternatives: string[];
  truncated: boolean;
};

function validId(value: unknown): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= 200 &&
    value === value.trim() && !/[\p{C}\p{Zl}\p{Zp}]/u.test(value);
}

export function parseGatewayAdmission(value: unknown): GatewayAdmission | undefined {
  if (!value || typeof value !== "object") return undefined;
  const row = value as Record<string, unknown>;
  if (row.provider !== "omniroute" || row.inference_requested !== false ||
      typeof row.saved_free !== "boolean" || typeof row.alternatives_truncated !== "boolean" ||
      !gatewayAdmissionStatuses.includes(row.status as GatewayAdmissionStatus) ||
      !(validId(row.selected) || row.selected === "") || (row.selected === "" && row.saved_free) ||
      !Array.isArray(row.alternatives) || row.alternatives.length > 20 ||
      !row.alternatives.every(validId) || new Set(row.alternatives).size !== row.alternatives.length ||
      row.alternatives.includes(row.selected)) return undefined;
  if ((row.status === "no_selection" && row.selected !== "") ||
      (["not_listed", "ambiguous", "zero_price_unverified", "advertised_free"].includes(String(row.status)) && row.selected === "")) return undefined;
  return { selected: row.selected, savedFree: row.saved_free, status: row.status as GatewayAdmissionStatus,
    alternatives: row.alternatives, truncated: row.alternatives_truncated };
}
