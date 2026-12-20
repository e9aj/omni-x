export type AppearancePreferences = { theme: "dark" | "light" | "system"; density: "comfortable" | "compact"; fontSize: number; sidebarWidth: number; contextWidth: number; contextVisible: boolean; reducedMotion: boolean; accent: "white" | "silver" | "grey" };
export type WorkspaceProfile = {
  id: string; name: string; appearance: AppearancePreferences; sidebarCollapsed: boolean;
  communication?: "concise" | "balanced" | "detailed";
  reasoning?: "low" | "standard" | "high";
  provider?: string; model?: string; mode?: "FREE" | "SMART" | "PERFORMANCE"; contentPreference?: "standard" | "creative" | "open";
  workforceId?: string; workflowId?: string; brainNotePath?: string;
};
