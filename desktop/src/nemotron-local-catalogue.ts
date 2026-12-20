export type LocalCatalogue = {
  endpoint: string; requested_id: string; models: { id: string; context_length: number | null }[];
  omitted: number; identity_verified: false; inference_sent: false;
};

export function validLocalModelId(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z0-9][A-Za-z0-9._/:-]{0,199}$/.test(value) &&
    !value.includes("..") && !value.includes("//") && !/[/:]$/.test(value);
}

export function parseLocalCatalogue(raw: unknown, endpoint: string): LocalCatalogue {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid catalogue.");
  const value = raw as LocalCatalogue;
  if (value.endpoint !== endpoint || !validLocalModelId(value.requested_id) || value.identity_verified !== false ||
      value.inference_sent !== false || !Number.isSafeInteger(value.omitted) || value.omitted < 0 || value.omitted > 200 ||
      !Array.isArray(value.models) || value.models.length + value.omitted > 200 ||
      value.models.some(item => !item || !validLocalModelId(item.id) ||
        (item.context_length !== null && (!Number.isSafeInteger(item.context_length) ||
          item.context_length < 1 || item.context_length > 10_000_000))) ||
      new Set(value.models.map(item => item.id)).size !== value.models.length) throw new Error("Invalid catalogue.");
  return value;
}
