export type GoalAllowanceReviewData = { goal_id: string; step_index: number; step_id: string;
  settled_tasks: { total: number; completed: number; failed: number; cancelled: number };
  current: { request: { limit_count: number; used: number }; token: { limit_count: number; reserved: number; reported: number; unreported: number } };
  proposed: { request_limit: number; token_limit: number }; reason: string; review_sha256: string };

export function parseGoalAllowanceReview(value: unknown, goalId: string, requests: number, tokens: number, reason: string): GoalAllowanceReviewData {
  if (!value || typeof value !== "object") throw new Error("Invalid allowance preview.");
  const r = value as GoalAllowanceReviewData;
  const count = (n: unknown) => typeof n === "number" && Number.isSafeInteger(n) && n >= 0;
  const identifier = (s: unknown) => typeof s === "string" && s.length > 0 && s.length <= 200 && !/[\x00-\x1f\x7f]/.test(s);
  const t = r.settled_tasks, q = r.current?.request, k = r.current?.token;
  if (r.goal_id !== goalId || !count(r.step_index) || !identifier(r.step_id) || !t || !q || !k ||
      ![t.total, t.completed, t.failed, t.cancelled, q.limit_count, q.used, k.limit_count, k.reserved, k.reported, k.unreported].every(count) ||
      t.total !== t.completed + t.failed + t.cancelled || !r.proposed ||
      r.proposed.request_limit !== requests || r.proposed.token_limit !== tokens ||
      requests < q.limit_count || requests <= q.used || tokens < k.limit_count || tokens <= k.reserved ||
      requests === q.limit_count && tokens === k.limit_count || r.reason !== reason.trim() ||
      typeof r.review_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(r.review_sha256)) throw new Error("Invalid allowance preview.");
  return r;
}
