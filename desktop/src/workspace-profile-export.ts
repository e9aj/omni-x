import type { PortableWorkspaceProfile } from "./workspace-profile-import";

/** Build the portable allowlisted profile without loading the import validator. */
export function exportableWorkspaceProfile(item: {
  name: string;
  appearance: PortableWorkspaceProfile["appearance"];
  sidebarCollapsed: boolean;
  communication?: PortableWorkspaceProfile["communication"];
  reasoning?: PortableWorkspaceProfile["reasoning"];
}): PortableWorkspaceProfile {
  return {
    version: 1,
    name: item.name,
    appearance: { ...item.appearance },
    sidebarCollapsed: item.sidebarCollapsed,
    communication: item.communication ?? "balanced",
    reasoning: item.reasoning ?? "standard",
  };
}
