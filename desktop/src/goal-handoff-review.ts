export type GoalHandoff = { goal_id: string; step_id: string; step_index: number; status: "ready" | "unavailable";
  handoff_chars: number | null; handoff_sha256: string | null; sources: Array<{ step_id: string; milestone: number;
    relation: "direct" | "transitive" | "recent"; excerpt_chars: number; observation_chars: number;
    excerpt_truncated: boolean; observation_truncated: boolean }> };

export function goalHandoffRows(value: GoalHandoff, goalId: string, index: number, steps: Array<{ id: string; title: string }>) {
  if (!value || value.goal_id !== goalId || value.step_index !== index || value.step_id !== steps[index]?.id ||
      !Array.isArray(value.sources) || value.sources.length > index || index > 9 ||
      (value.status === "unavailable" ? value.sources.length !== 0 || value.handoff_chars !== null || value.handoff_sha256 !== null :
        value.status !== "ready" || !Number.isSafeInteger(value.handoff_chars) || value.handoff_chars! < 0 || value.handoff_chars! > 10000 ||
        typeof value.handoff_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(value.handoff_sha256))) throw new Error("Invalid handoff");
  let last = 0;
  return value.sources.map(source => {
    if (!Number.isSafeInteger(source.milestone) || source.milestone <= last || source.milestone > index ||
        steps[source.milestone - 1]?.id !== source.step_id || !["direct", "transitive", "recent"].includes(source.relation) ||
        !Number.isSafeInteger(source.excerpt_chars) || source.excerpt_chars < 0 ||
        !Number.isSafeInteger(source.observation_chars) || source.observation_chars < 0 || source.observation_chars > 500 ||
        typeof source.excerpt_truncated !== "boolean" || typeof source.observation_truncated !== "boolean") throw new Error("Invalid handoff source");
    last = source.milestone;
    return { ...source, title: steps[source.milestone - 1].title };
  });
}

/** Verify explicitly requested local text against the previously displayed fingerprint. */
export async function verifiedGoalHandoffText(raw: unknown, review: GoalHandoff): Promise<string> {
  const invalid = (): never => { throw new Error("The exact handoff could not be verified."); };
  if (!raw || typeof raw !== "object" || Array.isArray(raw) || review.status !== "ready" ||
      typeof review.handoff_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(review.handoff_sha256) ||
      !Number.isSafeInteger(review.handoff_chars) || review.handoff_chars! < 1 || review.handoff_chars! > 10000 ||
      !globalThis.crypto?.subtle) return invalid();
  const value = raw as Record<string, unknown>;
  if (Object.keys(value).sort().join(",") !== "goal_id,handoff_sha256,step_id,step_index,text" ||
      value.goal_id !== review.goal_id || value.step_id !== review.step_id || value.step_index !== review.step_index ||
      value.handoff_sha256 !== review.handoff_sha256 || typeof value.text !== "string" ||
      value.text.length > 20000 || Array.from(value.text).length !== review.handoff_chars) return invalid();
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value.text));
  const actual = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("");
  if (actual !== review.handoff_sha256) return invalid();
  return value.text;
}
