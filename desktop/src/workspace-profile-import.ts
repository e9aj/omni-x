export type PortableWorkspaceProfile = {
  version: 1;
  name: string;
  appearance: {
    theme: "dark" | "light" | "system";
    density: "comfortable" | "compact";
    fontSize: number;
    sidebarWidth: number;
    contextWidth: number;
    contextVisible: boolean;
    reducedMotion: boolean;
    accent: "white" | "silver" | "grey";
  };
  sidebarCollapsed: boolean;
  communication: "concise" | "balanced" | "detailed";
  reasoning: "low" | "standard" | "high";
};

export type WorkspaceProfileImportReview = { exactSource: string; profile: PortableWorkspaceProfile };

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

export function parsePortableWorkspaceProfile(raw: string): PortableWorkspaceProfile {
  if (new TextEncoder().encode(raw).byteLength > 64 * 1024) throw new Error("Profile JSON must be 64 KB or smaller.");
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Choose a valid OMNI-X profile export.");
  const item = value as Record<string, unknown>;
  const exactKeys = ["version", "name", "appearance", "sidebarCollapsed", "communication", "reasoning"];
  if (Object.keys(item).some((key) => !exactKeys.includes(key)) || exactKeys.some((key) => !(key in item))) throw new Error("This profile contains unsupported fields. Exported profiles never include provider, account, path or team identifiers.");
  if (item.version !== 1 || typeof item.name !== "string" || !item.name.trim() || item.name.length > 50 || /[\u0000-\u001f\u007f]/.test(item.name) || typeof item.sidebarCollapsed !== "boolean" || (item.communication !== "concise" && item.communication !== "balanced" && item.communication !== "detailed") || (item.reasoning !== "low" && item.reasoning !== "standard" && item.reasoning !== "high")) throw new Error("Profile version or preference values are invalid.");
  if (!item.appearance || typeof item.appearance !== "object" || Array.isArray(item.appearance)) throw new Error("Profile appearance settings are missing.");
  const appearance = item.appearance as Record<string, unknown>;
  const appearanceKeys = ["theme", "density", "fontSize", "sidebarWidth", "contextWidth", "contextVisible", "reducedMotion", "accent"];
  if (Object.keys(appearance).some((key) => !appearanceKeys.includes(key)) || appearanceKeys.some((key) => !(key in appearance))) throw new Error("Profile appearance contains unsupported fields.");
  const { theme, density, accent, fontSize, sidebarWidth, contextWidth, contextVisible, reducedMotion } = appearance;
  if ((theme !== "dark" && theme !== "light" && theme !== "system") || (density !== "comfortable" && density !== "compact") || (accent !== "white" && accent !== "silver" && accent !== "grey") || typeof fontSize !== "number" || !Number.isFinite(fontSize) || fontSize < 12 || fontSize > 18 || typeof sidebarWidth !== "number" || !Number.isFinite(sidebarWidth) || sidebarWidth < 208 || sidebarWidth > 300 || typeof contextWidth !== "number" || !Number.isFinite(contextWidth) || contextWidth < 280 || contextWidth > 440 || typeof contextVisible !== "boolean" || typeof reducedMotion !== "boolean") throw new Error("Profile appearance values are invalid or outside supported limits.");
  return { version: 1, name: item.name.trim(), appearance: { theme, density, accent, fontSize, sidebarWidth, contextWidth, contextVisible, reducedMotion }, sidebarCollapsed: item.sidebarCollapsed, communication: item.communication, reasoning: item.reasoning } as PortableWorkspaceProfile;
}

function checkNewProfile(profile: PortableWorkspaceProfile, names: string[], count: number): void {
  if (count >= 12) throw new Error("Delete a saved profile before importing; this device supports up to 12 profiles.");
  if (names.some((name) => name.toLocaleLowerCase() === profile.name.toLocaleLowerCase())) throw new Error("A profile with that name already exists. Rename the imported profile and try again.");
}

export function reviewWorkspaceProfileImport(raw: string, names: string[], count: number): WorkspaceProfileImportReview {
  const profile = parsePortableWorkspaceProfile(raw);
  checkNewProfile(profile, names, count);
  return { exactSource: raw, profile };
}

export function confirmWorkspaceProfileImport(review: WorkspaceProfileImportReview, raw: string, names: string[], count: number): PortableWorkspaceProfile {
  if (raw !== review.exactSource) throw new Error("Profile JSON changed after review. Review it again before importing.");
  const checked = reviewWorkspaceProfileImport(raw, names, count).profile;
  if (JSON.stringify(checked) !== JSON.stringify(review.profile)) throw new Error("Profile preferences changed after review. Review them again before importing.");
  return checked;
}
