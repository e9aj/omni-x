import { isTokenRegressionEvidence, type TokenRegressionEvidence } from "./workforce-token-regression.ts";

export type ImprovementInboxProposal = {
  id: string; workforce_id: string; agent_id: string; source_revision: string;
  agent_role: string; signal: "repeated_failures" | "retry_pressure" | "low_user_ratings" | "token_regression";
  proposed_instruction: string; evidence_sha256: string; evidence_current: boolean;
  evidence: { settled_tasks: number; failed_tasks: number; failed_rate: number;
    average_user_rating: number | null; rating_count: number; comparison_note: string; token_regression?: TokenRegressionEvidence };
  state: "pending" | "approved"; created: number; updated: number;
};
export type ImprovementInboxPage = { proposals: ImprovementInboxProposal[];
  older_cursor: string | null; page_limit: 20; disclosure: string };

const idPattern = /^[0-9a-f-]{36}$/;
const digestPattern = /^[0-9a-f]{64}$/;
const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const isNonNegativeInt = (value: unknown): value is number =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= 0;

/** Validate an authenticated, read-only proposal page before showing owner controls. */
export function parseImprovementInboxPage(value: unknown, before?: { id: string; created: number }): ImprovementInboxPage {
  if (!isRecord(value) || value.page_limit !== 20 || !Array.isArray(value.proposals) ||
      value.proposals.length > 20 || typeof value.disclosure !== "string" || value.disclosure.length > 500 ||
      !(value.older_cursor === null || typeof value.older_cursor === "string" && idPattern.test(value.older_cursor))) {
    throw new Error("Improvement inbox page is invalid.");
  }
  let previous = before;
  const ids = new Set<string>();
  for (const raw of value.proposals) {
    if (!isRecord(raw) || typeof raw.id !== "string" || !idPattern.test(raw.id) || ids.has(raw.id) ||
        typeof raw.workforce_id !== "string" || !idPattern.test(raw.workforce_id) ||
        typeof raw.agent_id !== "string" || !idPattern.test(raw.agent_id) ||
        typeof raw.source_revision !== "string" || !digestPattern.test(raw.source_revision) ||
        typeof raw.agent_role !== "string" || !raw.agent_role || raw.agent_role.length > 100 ||
        !["repeated_failures", "retry_pressure", "low_user_ratings", "token_regression"].includes(String(raw.signal)) ||
        typeof raw.proposed_instruction !== "string" || !raw.proposed_instruction || raw.proposed_instruction.length > 15_000 ||
        typeof raw.evidence_sha256 !== "string" || !digestPattern.test(raw.evidence_sha256) ||
        typeof raw.evidence_current !== "boolean" || !["pending", "approved"].includes(String(raw.state)) ||
        typeof raw.created !== "number" || !Number.isFinite(raw.created) || raw.created < 0 ||
        typeof raw.updated !== "number" || !Number.isFinite(raw.updated) || raw.updated < raw.created ||
        !isRecord(raw.evidence) || !isNonNegativeInt(raw.evidence.settled_tasks) ||
        !isNonNegativeInt(raw.evidence.failed_tasks) ||
        raw.evidence.failed_tasks > raw.evidence.settled_tasks ||
        typeof raw.evidence.failed_rate !== "number" || !Number.isFinite(raw.evidence.failed_rate) ||
        raw.evidence.failed_rate < 0 || raw.evidence.failed_rate > 1 ||
        !(raw.evidence.average_user_rating === null || typeof raw.evidence.average_user_rating === "number" &&
          Number.isFinite(raw.evidence.average_user_rating) && raw.evidence.average_user_rating >= 1 && raw.evidence.average_user_rating <= 5) ||
        !isNonNegativeInt(raw.evidence.rating_count) ||
        (raw.signal === "token_regression" ? !isTokenRegressionEvidence(raw.evidence.token_regression) : Object.hasOwn(raw.evidence, "token_regression")) ||
        typeof raw.evidence.comparison_note !== "string" || raw.evidence.comparison_note.length > 300) {
      throw new Error("Improvement inbox proposal is invalid.");
    }
    if (previous && !(raw.created < previous.created || raw.created === previous.created && raw.id < previous.id)) {
      throw new Error("Improvement inbox order changed.");
    }
    ids.add(raw.id);
    previous = { id: raw.id, created: raw.created };
  }
  if (value.older_cursor !== null &&
      (value.proposals.length !== 20 || value.older_cursor !== value.proposals.at(-1)?.id)) {
    throw new Error("Improvement inbox cursor is invalid.");
  }
  return value as ImprovementInboxPage;
}
