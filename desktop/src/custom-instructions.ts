export const instructionLevels = ["Global", "Workspace", "Project", "Team", "Agent", "Task"] as const;
export type InstructionEntry = { level: string; scope: string[]; revision: number; content: string; content_sha256: string };
export type InstructionResolution = { scope: string[]; entries: InstructionEntry[]; resolution_sha256: string; draft: string };
export type ChatInstructionSelection = { scope: string[]; resolution_sha256: string };

export function chatInstructionSelection(result: InstructionResolution, scope: string[]): ChatInstructionSelection {
  if (!sameInstructionScope(result.scope, scope) || !/^[a-f0-9]{64}$/.test(result.resolution_sha256) ||
      typeof result.draft !== "string" || !result.draft || !Array.isArray(result.entries) ||
      result.entries.length !== scope.length + 1 || result.entries.some((entry, index) =>
        !sameInstructionScope(entry.scope, scope.slice(0, index)) || entry.level !== instructionLevels[index].toLowerCase() ||
        typeof entry.content !== "string" || !Number.isInteger(entry.revision) || entry.revision < 0)) {
    throw new Error("No valid saved preferences were returned for this scope.");
  }
  return { scope: [...scope], resolution_sha256: result.resolution_sha256 };
}
export type InstructionVersion = { revision: number; content: string; content_sha256: string; restored_from: number | null; created: number };
export type InstructionEdit = { scope: string[]; expected_revision: number; content: string; restored_from: number | null; review_sha256: string };
export type InstructionHistory = { scope: string[]; versions: InstructionVersion[]; next_before: number | null };

export function instructionScope(names: string[], depth: number): string[] {
  if (!Number.isInteger(depth) || depth < 0 || depth > 5 || names.length < depth) throw new Error("Select a valid scope.");
  const parts = names.slice(0, depth).map((name) => name.trim());
  if (parts.some((part) => !/^[A-Za-z0-9][A-Za-z0-9_. -]{0,79}$/.test(part))) {
    throw new Error("Enter a name for each selected scope level, using letters, numbers, spaces, dots, underscores or hyphens.");
  }
  return parts.map((part) => part.toLowerCase());
}

export function sameInstructionScope(left: string[], right: string[]): boolean {
  return Array.isArray(left) && left.length === right.length && left.every((part, index) => part === right[index]);
}

export function sameInstructionResolution(left: InstructionResolution, right: InstructionResolution): boolean {
  return sameInstructionScope(left.scope, right.scope) && /^[a-f0-9]{64}$/.test(left.resolution_sha256) &&
    left.resolution_sha256 === right.resolution_sha256 && left.draft === right.draft;
}
