export const WORKSPACE_PROFILES_KEY = "omnix-workspace-profiles";

type ProfileStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** Refuse partial parsing before a later profile edit can overwrite saved data. */
export function requireCompleteWorkspaceProfiles<T extends { id: string }>(sourceCount: number, profiles: T[]): T[] {
  if (!Number.isInteger(sourceCount) || sourceCount < 0 || sourceCount > 12 || profiles.length !== sourceCount ||
      profiles.some(profile => !profile.id || typeof profile.id !== "string") ||
      new Set(profiles.map(profile => profile.id)).size !== profiles.length) {
    throw new Error("Saved workspace profiles are incomplete or ambiguous. Existing data was left unchanged.");
  }
  return profiles;
}

/** Keep original records intact when adding or deleting a profile. */
export function prepareWorkspaceProfileList<T extends { id: string }>(source: string | null, next: readonly T[]): unknown[] {
  if (source !== null && source.length > 128000) throw new Error("Saved profiles exceed the review limit.");
  const previous: unknown = JSON.parse(source ?? "[]");
  if (!Array.isArray(previous) || previous.length > 12 ||
      !previous.every(item => item && typeof item === "object" && !Array.isArray(item) && typeof item.id === "string")) {
    throw new Error("Saved profiles could not be verified. Reload before editing.");
  }
  requireCompleteWorkspaceProfiles(previous.length, previous);
  requireCompleteWorkspaceProfiles(next.length, [...next]);
  const byId = new Map(previous.map(item => [item.id, item]));
  return next.map(item => byId.get(item.id) ?? item);
}

/** Commit an exact local snapshot before the UI reports a profile change. */
export function persistWorkspaceProfiles(storage: ProfileStorage, profiles: readonly unknown[], expected?: string | null): void {
  let previous: string | null;
  let encoded: string;
  try {
    previous = storage.getItem(WORKSPACE_PROFILES_KEY);
    encoded = JSON.stringify(profiles);
  } catch {
    throw new Error("Profile persistence is unconfirmed. Reload and inspect saved profiles before retrying.");
  }
  if (expected !== undefined && previous !== expected) {
    throw new Error("Saved profiles changed elsewhere. Reload them before editing.");
  }
  try {
    storage.setItem(WORKSPACE_PROFILES_KEY, encoded);
    if (storage.getItem(WORKSPACE_PROFILES_KEY) !== encoded) throw new Error("readback mismatch");
  } catch {
    let restored = false;
    try {
      if (previous === null) storage.removeItem(WORKSPACE_PROFILES_KEY);
      else storage.setItem(WORKSPACE_PROFILES_KEY, previous);
      restored = storage.getItem(WORKSPACE_PROFILES_KEY) === previous;
    } catch { /* Keep the outcome explicitly uncertain. */ }
    throw new Error(restored
      ? "Profile was not changed because local persistence failed."
      : "Profile persistence is unconfirmed. Reload and inspect saved profiles before retrying.");
  }
}
