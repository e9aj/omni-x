export const integrationEventLabels = {
  installed: "Install recorded (metadata only)", enabled: "Enabled in registry",
  disabled: "Disabled in registry", revoked: "Revoked in registry",
  configured: "Configuration recorded", "configuration-cleared": "Configuration cleared",
} as const;

type IntegrationEvent = keyof typeof integrationEventLabels;
export type IntegrationHistoryPage = { name: string; events: Array<{ id: string; event: IntegrationEvent; created: number }>; next_before: string | null };

/** Validate the exact requested integration and exclusive cursor before showing a page. */
export function requireIntegrationHistory(value: unknown, name: string, before: string | null): IntegrationHistoryPage {
  if (!value || typeof value !== "object") throw new Error("Integration history is unavailable.");
  const page = value as IntegrationHistoryPage;
  const id = (v: unknown): v is string => typeof v === "string" && /^[1-9][0-9]{0,18}$/.test(v) && BigInt(v) <= 9223372036854775807n;
  if (page.name !== name || !Array.isArray(page.events) || page.events.length > 25 ||
      !page.events.every((entry, index) => entry && id(entry.id) && Object.hasOwn(integrationEventLabels, entry.event) &&
        Number.isFinite(entry.created) && entry.created > 0 && entry.created <= 253402300799 &&
        (index ? BigInt(entry.id) < BigInt(page.events[index - 1].id) : before === null || (id(before) && BigInt(entry.id) < BigInt(before)))) ||
      !(page.next_before === null || (id(page.next_before) && page.events.length === 25 && page.next_before === page.events[24].id))) {
    throw new Error("Integration history does not match this request.");
  }
  return page;
}
