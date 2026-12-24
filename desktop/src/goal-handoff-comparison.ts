export type HandoffFingerprint = { goalId: string; stepId: string; sources: Array<{ milestone: number; stepId: string; digest: string }> };

/** Fingerprint already verified handoff text locally. Retain no evidence text. */
export async function fingerprintGoalHandoff(text: string, goalId: string, stepId: string, steps: Array<{ id: string }>): Promise<HandoffFingerprint> {
  if (text.length > 20000) throw new Error("Invalid handoff");
  const newline = text.lastIndexOf(String.fromCharCode(10));
  if (text && newline < 0) throw new Error("Invalid handoff");
  const entries: unknown = newline < 0 ? [] : JSON.parse(text.slice(newline + 1));
  if (!Array.isArray(entries) || entries.length > 10) throw new Error("Invalid handoff");
  const seen = new Set<number>();
  const sources = [];
  for (const entry of entries) {
    if (!entry || !Number.isInteger(entry.milestone) || entry.milestone < 1 || entry.milestone > 10 ||
        seen.has(entry.milestone) || !steps[entry.milestone - 1]?.id || typeof entry.cited_result_excerpt !== "string") throw new Error("Invalid handoff");
    seen.add(entry.milestone);
    const bytes = new TextEncoder().encode(JSON.stringify(entry));
    if (bytes.length > 40000) throw new Error("Invalid handoff");
    const hash = await crypto.subtle.digest("SHA-256", bytes);
    sources.push({ milestone: entry.milestone as number, stepId: steps[entry.milestone - 1].id,
      digest: Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("") });
  }
  return { goalId, stepId, sources };
}

export function compareGoalHandoffs(before: HandoffFingerprint, after: HandoffFingerprint) {
  if (before.goalId !== after.goalId || before.stepId !== after.stepId) throw new Error("Different milestone");
  const old = new Map(before.sources.map(source => [source.stepId, source]));
  const current = new Map(after.sources.map(source => [source.stepId, source]));
  return [...new Set([...old.keys(), ...current.keys()])].map(stepId => ({
    stepId, milestone: (current.get(stepId) ?? old.get(stepId))!.milestone,
    status: !old.has(stepId) ? "added" : !current.has(stepId) ? "removed" :
      old.get(stepId)!.digest === current.get(stepId)!.digest ? "unchanged" : "changed",
  })).sort((a, b) => a.milestone - b.milestone);
}
