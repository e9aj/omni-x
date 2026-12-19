import type { WorkspacePreferences } from "./workspace-profile-update.ts";

export type WorkspacePreferenceUndo = { before: WorkspacePreferences; applied: WorkspacePreferences };

function copyPreferences(value: WorkspacePreferences): WorkspacePreferences {
  return { appearance: { ...value.appearance }, sidebarCollapsed: value.sidebarCollapsed,
    communication: value.communication, reasoning: value.reasoning };
}

function preferenceKey(value: WorkspacePreferences): string {
  const a = value.appearance;
  return JSON.stringify([a.theme, a.density, a.fontSize, a.sidebarWidth, a.contextWidth,
    a.contextVisible, a.reducedMotion, a.accent, value.sidebarCollapsed, value.communication, value.reasoning]);
}

/** Only reversible display and response preferences are retained in memory. */
export function prepareWorkspacePreferenceUndo(before: WorkspacePreferences, applied: WorkspacePreferences): WorkspacePreferenceUndo | null {
  if (preferenceKey(before) === preferenceKey(applied)) return null;
  return { before: copyPreferences(before), applied: copyPreferences(applied) };
}

export function confirmWorkspacePreferenceUndo(undo: WorkspacePreferenceUndo, current: WorkspacePreferences): WorkspacePreferences {
  if (preferenceKey(undo.applied) !== preferenceKey(current)) throw new Error("Preferences changed since activation. Restore them manually to preserve your edits.");
  return copyPreferences(undo.before);
}

/** Read the requested note before any activation changes are made. */
export async function prepareWorkspaceNote(path: string, read: (path: string) => Promise<unknown>): Promise<{ path: string; content: string } | null> {
  if (!path) return null;
  const result = await read(path);
  if (!result || typeof result !== "object" || !("content" in result) || typeof result.content !== "string") {
    throw new Error("The saved Brain note could not be verified. No workspace changes were made.");
  }
  return { path, content: result.content };
}
