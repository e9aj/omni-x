export type ReconsiderationEntry = {
  id: string; workforce_id: string; role: string; source_revision: string;
  signal: "repeated_failures" | "retry_pressure" | "low_user_ratings" | "token_regression";
  rejection_event_id: number; evidence_sha256: string;
};
export type ReconsiderationPage = { entries: ReconsiderationEntry[]; older_cursor: string | null; scanned_count: number };
const id = (v: unknown): v is string => typeof v === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(v);
const digest = (v: unknown): v is string => typeof v === "string" && /^[0-9a-f]{64}$/.test(v);

export function requireReconsiderationPage(value: unknown): ReconsiderationPage {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid reconsideration inbox.");
  const p = value as ReconsiderationPage;
  if (!Array.isArray(p.entries) || p.entries.length > 20 || !Number.isSafeInteger(p.scanned_count) ||
      p.scanned_count < p.entries.length || p.scanned_count > 20 || (p.older_cursor !== null && !id(p.older_cursor)) ||
      p.entries.some(e => !e || !id(e.id) || !id(e.workforce_id) || !digest(e.source_revision) || !digest(e.evidence_sha256) ||
        typeof e.role !== "string" || !e.role || e.role.length > 100 || /[\u0000-\u001f\u007f]/u.test(e.role) ||
        !["repeated_failures", "retry_pressure", "low_user_ratings", "token_regression"].includes(e.signal) ||
        !Number.isSafeInteger(e.rejection_event_id) || e.rejection_event_id < 1) ||
      new Set(p.entries.map(e => e.id)).size !== p.entries.length) throw new Error("Invalid reconsideration inbox.");
  return p;
}
