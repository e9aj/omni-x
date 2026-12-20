export type CatalogueSnapshot = { models: string[]; checkedAt: number };
export type CatalogueDelta = { added: string[]; removed: string[]; unchanged: string[] };

/** Accept only bounded identifiers from the existing approved discovery response. */
export function catalogueSnapshot(raw: unknown, checkedAt: number): CatalogueSnapshot {
  if (!raw || typeof raw !== "object" || Array.isArray(raw) || !Number.isFinite(checkedAt) || checkedAt <= 0) {
    throw new Error("The model catalogue response is invalid.");
  }
  const models = (raw as { models?: unknown }).models;
  if (!Array.isArray(models) || models.length > 200 || models.some((id) =>
    typeof id !== "string" || !id.trim() || id !== id.trim() || id.length > 200 ||
    /[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u.test(id)) ||
    new Set(models).size !== models.length) throw new Error("The model catalogue response is invalid.");
  return { models: [...models].sort(), checkedAt };
}

export function compareCatalogues(baseline: CatalogueSnapshot, current: CatalogueSnapshot): CatalogueDelta {
  const before = new Set(baseline.models), after = new Set(current.models);
  return {
    added: current.models.filter((id) => !before.has(id)),
    removed: baseline.models.filter((id) => !after.has(id)),
    unchanged: current.models.filter((id) => before.has(id)),
  };
}
