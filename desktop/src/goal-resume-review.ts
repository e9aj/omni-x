export type GoalResumeReviewData = { goal_id: string; step_index: number; step_id: string; operation: "start" | "resume"; request_limit: number;
  requests_used: number; token_limit: number; tokens_reserved: number; tokens_reported: number; tokens_unreported: number;
  runtime_mode: string; tool_policy: string; provider: string; model: string; paid_use_enabled: boolean;
  dispatch_expires_at: number | null; dispatch_window_seconds: number | null;
  handoff_sha256: string; review_sha256: string };

export function parseGoalResumeReview(value: unknown, goalId: string, cursor: number, stepId: string, starting = false): GoalResumeReviewData {
  if (!value || typeof value !== "object") throw new Error("Invalid resume review");
  const r = value as GoalResumeReviewData;
  const identifier = (text: unknown) => typeof text === "string" && text.length > 0 && text.length <= 200 && !/[\x00-\x1f\x7f]/.test(text);
  if (r.goal_id !== goalId || r.step_index !== cursor || r.step_id !== stepId || r.operation !== (starting ? "start" : "resume") ||
      ![r.request_limit, r.requests_used, r.token_limit, r.tokens_reserved, r.tokens_reported, r.tokens_unreported]
        .every(n => Number.isSafeInteger(n) && n >= 0) || r.requests_used >= r.request_limit || r.tokens_reserved >= r.token_limit ||
      !["FREE", "SMART", "PERFORMANCE"].includes(r.runtime_mode) || !["deny", "ask", "allow"].includes(r.tool_policy) ||
      (r.dispatch_expires_at !== null && (typeof r.dispatch_expires_at !== "number" || !Number.isFinite(r.dispatch_expires_at) || r.dispatch_expires_at <= 0)) ||
      (r.dispatch_window_seconds !== null && (!Number.isSafeInteger(r.dispatch_window_seconds) || r.dispatch_window_seconds < 60 || r.dispatch_window_seconds > 86400)) ||
      !identifier(r.provider) || !identifier(r.model) || typeof r.paid_use_enabled !== "boolean" ||
      typeof r.handoff_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(r.handoff_sha256) ||
      typeof r.review_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(r.review_sha256)) throw new Error("Invalid resume review");
  return r;
}
