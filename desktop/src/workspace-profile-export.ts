import type { PortableWorkspaceProfile } from "./workspace-profile-import";

/** Build the portable allowlisted profile without loading the import validator. */
export function exportableWorkspaceProfile(item: {
  name: string;
  appearance: PortableWorkspaceProfile["appearance"];
  sidebarCollapsed: boolean;
  communication?: PortableWorkspaceProfile["communication"];
  reasoning?: PortableWorkspaceProfile["reasoning"];
}): PortableWorkspaceProfile {
  const { theme, density, fontSize, sidebarWidth, contextWidth, contextVisible, reducedMotion, accent } = item.appearance;
  return {
    version: 1,
    name: item.name,
    // Saved preferences can contain legacy or unrecognised fields at runtime.
    appearance: { theme, density, fontSize, sidebarWidth, contextWidth, contextVisible, reducedMotion, accent },
    sidebarCollapsed: item.sidebarCollapsed,
    communication: item.communication ?? "balanced",
    reasoning: item.reasoning ?? "standard",
  };
}
