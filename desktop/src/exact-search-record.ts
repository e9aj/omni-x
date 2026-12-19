/** Choose one fresh local record by identity; never fall back to stale view state. */
export function exactSearchRecord<T extends { id: string }>(records: unknown, id: string, kind: string): T {
  if (!/^[a-f0-9-]{36}$/.test(id) || !Array.isArray(records) || records.length > 1000 ||
      records.some((item) => !item || typeof item !== "object" || Array.isArray(item) || typeof item.id !== "string")) {
    throw new Error(`The saved ${kind} list could not be verified.`);
  }
  const matches = records.filter((item) => item.id === id);
  if (matches.length !== 1) throw new Error(`The exact saved ${kind} is unavailable. Search again.`);
  return matches[0] as T;
}
