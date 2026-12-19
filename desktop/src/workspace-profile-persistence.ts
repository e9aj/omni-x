export const WORKSPACE_PROFILES_KEY = "omnix-workspace-profiles";

type ProfileStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** Commit an exact local snapshot before the UI reports a profile change. */
export function persistWorkspaceProfiles(storage: ProfileStorage, profiles: readonly unknown[]): void {
  let previous: string | null;
  let encoded: string;
  try {
    previous = storage.getItem(WORKSPACE_PROFILES_KEY);
    encoded = JSON.stringify(profiles);
  } catch {
    throw new Error("Profile persistence is unconfirmed. Reload and inspect saved profiles before retrying.");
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
