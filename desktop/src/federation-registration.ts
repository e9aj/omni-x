export type AgentRegistration = {
  name: string; endpoint: string; kind: "agent"; protocol: "a2a"; auth: "none" | "bearer";
  billing: "unknown"; execution_policy: "discovery-only"; permissions: ["discover"];
};

type CatalogueEntry = Partial<AgentRegistration> & { id: string; name: string; endpoint: string; revoked: boolean };
const unsafe = /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/u;
const secretMarker = /(?:\b(?:api[_-]?key|access[_-]?token|password|client[_-]?secret)\s*[:=]\s*\S+|\bbearer\s+[A-Za-z0-9._~+/-]{12,}|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,})/iu;

/** Prepare inert local metadata only. The endpoint is never contacted here. */
export function prepareAgentRegistration(name: string, endpoint: string, auth: string): AgentRegistration {
  name = name.trim(); endpoint = endpoint.trim();
  if (!name || name.length > 100 || unsafe.test(name) || !endpoint || endpoint.length > 2048 ||
      unsafe.test(endpoint) || /[?#]/u.test(endpoint) || secretMarker.test(name) || secretMarker.test(endpoint) || /[\\\s]/u.test(endpoint) || !["none", "bearer"].includes(auth)) {
    throw new Error("Enter a valid name, HTTPS Agent Card URL and authentication type.");
  }
  let url: URL;
  try { url = new URL(endpoint); } catch { throw new Error("Enter a valid HTTPS Agent Card URL."); }
  if (url.protocol !== "https:" || !url.hostname || url.username || url.password || url.search || url.hash) {
    throw new Error("Use HTTPS without credentials, query parameters or fragments.");
  }
  return { name, endpoint: url.href, kind: "agent", protocol: "a2a", auth: auth as "none" | "bearer",
    billing: "unknown", execution_policy: "discovery-only", permissions: ["discover"] };
}

export function agentCatalogue(raw: unknown): CatalogueEntry[] {
  const entries = (raw as { connections?: unknown })?.connections;
  // The existing catalogue API returns at most 100 rows. A full page cannot prove absence.
  if (!Array.isArray(entries) || entries.length >= 100 || entries.some(item => !item ||
      typeof item.id !== "string" || !/^[a-f0-9-]{36}$/.test(item.id) ||
      typeof item.name !== "string" || typeof item.endpoint !== "string" || typeof item.revoked !== "boolean")) {
    throw new Error("The complete local connection catalogue could not be verified.");
  }
  return entries as CatalogueEntry[];
}

export function assertAgentAvailable(candidate: AgentRegistration, entries: CatalogueEntry[]) {
  if (entries.length >= 99) throw new Error("The local catalogue is too full to verify a new registration.");
  if (entries.some(item => !item.revoked && (item.name.toLowerCase() === candidate.name.toLowerCase() ||
      canonicalEndpoint(item.endpoint) === candidate.endpoint))) throw new Error("An active connection already uses this name or endpoint.");
}

function canonicalEndpoint(endpoint: string) {
  try { return new URL(endpoint).href; } catch { return endpoint; }
}

export function matchingAgentRegistrations(candidate: AgentRegistration, entries: CatalogueEntry[]) {
  return entries.filter(item => !item.revoked && item.name === candidate.name && item.endpoint === candidate.endpoint &&
    item.kind === candidate.kind && item.protocol === candidate.protocol && item.auth === candidate.auth &&
    item.billing === candidate.billing && item.execution_policy === candidate.execution_policy &&
    Array.isArray(item.permissions) && item.permissions.length === 1 && item.permissions[0] === "discover");
}

export function confirmAgentRegistration(review: AgentRegistration, name: string, endpoint: string, auth: string,
  entries: CatalogueEntry[]): AgentRegistration {
  const fresh = prepareAgentRegistration(name, endpoint, auth);
  if (JSON.stringify(fresh) !== JSON.stringify(review)) throw new Error("The registration changed. Review it again.");
  assertAgentAvailable(fresh, entries);
  return fresh;
}
