import { parsePortableWorkspaceProfile, type PortableWorkspaceProfile } from "./workspace-profile-import.ts";
import { persistWorkspaceProfiles, WORKSPACE_PROFILES_KEY } from "./workspace-profile-persistence.ts";

type StorageAccess = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export type WorkspacePreferences = Omit<PortableWorkspaceProfile, "version" | "name">;
type PreferenceChange = { label: string; before: string; after: string };
export type WorkspaceUpdateReview = { id: string; source: string; before: PortableWorkspaceProfile;
  after: PortableWorkspaceProfile; changes: PreferenceChange[] };
export type WorkspaceRenameReview = { id: string; source: string; before: string; after: string };

/** Review a local name change without changing any saved routing or references. */
export function reviewWorkspaceRename(storage: StorageAccess, id: string, proposed: string): WorkspaceRenameReview {
  const source = storage.getItem(WORKSPACE_PROFILES_KEY);
  const profiles = storedProfiles(source);
  const matches = profiles.filter((item) => item.id === id);
  const after = proposed.trim();
  if (!id || matches.length !== 1 || source === null || typeof matches[0].name !== "string") throw new Error("The saved profile could not be identified uniquely.");
  if (!after || after.length > 50 || /[\u0000-\u001f\u007f]/.test(after)) throw new Error("Enter a name up to 50 characters without control characters.");
  if (profiles.some((item) => item.id !== id && typeof item.name === "string" && item.name.toLocaleLowerCase() === after.toLocaleLowerCase())) throw new Error("A saved profile already uses that name.");
  const before = matches[0].name;
  if (before === after) throw new Error("Enter a different name to review.");
  return { id, source, before, after };
}

export function confirmWorkspaceRename(storage: StorageAccess, review: WorkspaceRenameReview, proposed: string): void {
  const fresh = reviewWorkspaceRename(storage, review.id, proposed);
  if (fresh.source !== review.source || fresh.before !== review.before || fresh.after !== review.after) throw new Error("The name or saved profiles changed after review. Review the rename again.");
  const profiles = storedProfiles(fresh.source).map((item) => item.id === fresh.id ? { ...item, name: fresh.after } : item);
  persistWorkspaceProfiles(storage, profiles, fresh.source);
}

function storedProfiles(source: string | null): Array<Record<string, unknown>> {
  if (source === null) throw new Error("No saved workspace profiles are available. Reload and try again.");
  if (source.length > 128_000) throw new Error("Saved workspace profiles exceed the review limit.");
  const value: unknown = JSON.parse(source);
  if (!Array.isArray(value) || value.length > 12 || !value.every((entry) => entry && typeof entry === "object" && !Array.isArray(entry))) {
    throw new Error("Saved workspace profiles could not be verified. No update was made.");
  }
  return value;
}

function changes(before: PortableWorkspaceProfile, after: PortableWorkspaceProfile): PreferenceChange[] {
  const fields: Array<[string, unknown, unknown]> = [
    ["Theme", before.appearance.theme, after.appearance.theme], ["Accent", before.appearance.accent, after.appearance.accent],
    ["Density", before.appearance.density, after.appearance.density], ["Font size", before.appearance.fontSize, after.appearance.fontSize],
    ["Sidebar width", before.appearance.sidebarWidth, after.appearance.sidebarWidth],
    ["Mission Control width", before.appearance.contextWidth, after.appearance.contextWidth],
    ["Mission Control visible", before.appearance.contextVisible, after.appearance.contextVisible],
    ["Reduced motion", before.appearance.reducedMotion, after.appearance.reducedMotion],
    ["Sidebar collapsed", before.sidebarCollapsed, after.sidebarCollapsed],
    ["Communication", before.communication, after.communication], ["Reasoning", before.reasoning, after.reasoning],
  ];
  return fields.filter(([, a, b]) => a !== b).map(([label, a, b]) => ({ label, before: String(a), after: String(b) }));
}

/** Review only portable preferences. The original record's routing and references stay untouched. */
export function reviewWorkspaceUpdate(storage: StorageAccess, id: string, current: WorkspacePreferences): WorkspaceUpdateReview {
  const source = storage.getItem(WORKSPACE_PROFILES_KEY);
  const profiles = storedProfiles(source);
  const matches = profiles.filter((entry) => entry.id === id);
  if (!id || matches.length !== 1 || source === null) throw new Error("The saved profile could not be identified uniquely.");
  const item = matches[0];
  const before = parsePortableWorkspaceProfile(JSON.stringify({ version: 1, name: item.name, appearance: item.appearance,
    sidebarCollapsed: item.sidebarCollapsed, communication: item.communication ?? "balanced", reasoning: item.reasoning ?? "standard" }));
  const after = parsePortableWorkspaceProfile(JSON.stringify({ version: 1, name: before.name, appearance: current.appearance,
    sidebarCollapsed: current.sidebarCollapsed, communication: current.communication, reasoning: current.reasoning }));
  return { id, source, before, after, changes: changes(before, after) };
}

/** Require the same stored snapshot and active preferences that were reviewed. */
export function confirmWorkspaceUpdate(storage: StorageAccess, review: WorkspaceUpdateReview, current: WorkspacePreferences): void {
  const fresh = reviewWorkspaceUpdate(storage, review.id, current);
  if (fresh.source !== review.source || JSON.stringify(fresh.before) !== JSON.stringify(review.before) ||
      JSON.stringify(fresh.after) !== JSON.stringify(review.after) || JSON.stringify(fresh.changes) !== JSON.stringify(review.changes)) {
    throw new Error("Preferences or saved profiles changed after review. Review the update again.");
  }
  if (!fresh.changes.length) throw new Error("There are no preference changes to save.");
  const profiles = storedProfiles(fresh.source).map((item) => item.id === review.id ? {
    ...item, appearance: fresh.after.appearance, sidebarCollapsed: fresh.after.sidebarCollapsed,
    communication: fresh.after.communication, reasoning: fresh.after.reasoning,
  } : item);
  persistWorkspaceProfiles(storage, profiles, fresh.source);
}
