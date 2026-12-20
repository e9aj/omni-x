export type CouncilRoutingPreviewResult = {
  mode: string;
  selection_basis: "explicit" | "selected" | "discovery_and_local_probe_health";
  routes: Array<{ provider: string; model: string; probe: "available" | "unavailable" | "untested" }>;
  read_only: true;
};

export function councilModelIds(text: string): { models: string[]; valid: boolean } {
  const models = text.split(",").map((item) => item.trim()).filter(Boolean);
  return { models, valid: models.length <= 5 && new Set(models).size === models.length &&
    models.every((model) => model.length <= 200 && !/[\u0000-\u001f\u007f]/.test(model)) };
}

export function parseCouncilRoutingPreview(value: unknown, mode: string): CouncilRoutingPreviewResult {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid route preview");
  const result = value as CouncilRoutingPreviewResult;
  if (result.mode !== mode || result.read_only !== true ||
      !["explicit", "selected", "discovery_and_local_probe_health"].includes(result.selection_basis) ||
      !Array.isArray(result.routes) || result.routes.length < 1 || result.routes.length > 5 ||
      result.routes.some((route) => !route || typeof route.provider !== "string" || !/^[a-z][a-z0-9-]{0,49}$/.test(route.provider) ||
        typeof route.model !== "string" || !route.model || route.model !== route.model.trim() || route.model.length > 200 ||
        /[,\u0000-\u001f\u007f]/.test(route.model) || !["available", "unavailable", "untested"].includes(route.probe)) ||
      new Set(result.routes.map((route) => route.provider)).size !== 1 ||
      new Set(result.routes.map((route) => route.model)).size !== result.routes.length) throw new Error("Invalid route preview");
  return result;
}
