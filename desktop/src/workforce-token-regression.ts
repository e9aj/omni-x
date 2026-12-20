export type TokenRegressionEvidence = {
  older_tasks: 3; recent_tasks: 3; older_average_tokens: number; recent_average_tokens: number;
  older_failed: number; recent_failed: number; older_average_rating: number; recent_average_rating: number;
  sample_sha256: string; route_sha256: string; assignment_sha256?: string;
};

export function isTokenRegressionEvidence(value: unknown): value is TokenRegressionEvidence {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const v = value as Record<string, unknown>;
  const keys = ["older_tasks", "recent_tasks", "older_average_tokens", "recent_average_tokens",
    "older_failed", "recent_failed", "older_average_rating", "recent_average_rating", "sample_sha256", "route_sha256"];
  if (Object.hasOwn(v, "assignment_sha256")) keys.push("assignment_sha256");
  return Object.keys(v).length === keys.length && keys.every(key => Object.hasOwn(v, key)) &&
    v.older_tasks === 3 && v.recent_tasks === 3 &&
    [v.older_failed, v.recent_failed].every(n => Number.isSafeInteger(n) && Number(n) >= 0 && Number(n) <= 3) &&
    [v.older_average_tokens, v.recent_average_tokens].every(n => typeof n === "number" && Number.isFinite(n) && n > 0) &&
    [v.older_average_rating, v.recent_average_rating].every(n => typeof n === "number" && Number.isFinite(n) && n >= 1 && n <= 5) &&
    [v.sample_sha256, v.route_sha256, ...(Object.hasOwn(v, "assignment_sha256") ? [v.assignment_sha256] : [])]
      .every(n => typeof n === "string" && /^[a-f0-9]{64}$/.test(n));
}
