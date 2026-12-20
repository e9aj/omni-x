import { isTokenRegressionEvidence } from "./workforce-token-regression.ts";

export type WorkforceProposalHistory = {
  proposal_id: string;
  truncated: boolean;
  older_cursor: number | null;
  historical_baseline_recorded: boolean;
  events: Array<{
    id: number;
    kind: "generated" | "refreshed" | "reopened" | "approved" | "rejected" | "withdrawn" | "applied" | "rolled_back";
    created: number;
    evidence_sha256?: string;
    previous_evidence_sha256?: string;
    approval_revoked?: boolean;
    reason_category?: "unsafe_instruction" | "insufficient_evidence" | "wrong_role" | "not_useful";
    applied_revision?: string;
    restored_revision?: string;
    trial_review_sha256?: string;
    trial_tradeoff_acknowledgements?: Array<"quality" | "duration" | "tokens">;
    evidence?: {
      settled_tasks: number; failed_tasks: number; rating_count: number;
      average_user_rating: number | null; duration_samples: number;
      average_duration_seconds: number | null; provider_reported_token_samples: number;
      average_provider_reported_tokens: number | null;
    };
  }>;
};

const digest = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const count = (value: unknown): value is number => Number.isInteger(value) && Number(value) >= 0 && Number(value) <= 500;
const measurement = (value: unknown): value is number | null => value === null ||
  (typeof value === "number" && Number.isFinite(value) && value >= 0);
const exactKeys = (value: Record<string, unknown>, keys: string[]) =>
  Object.keys(value).length === keys.length && keys.every((key) => Object.hasOwn(value, key));

export function parseWorkforceProposalHistory(value: unknown, expectedId: string): WorkforceProposalHistory {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Proposal history is invalid.");
  const history = value as Record<string, unknown>;
  if (!exactKeys(history, ["proposal_id", "events", "truncated", "historical_baseline_recorded", "older_cursor"]) ||
      history.proposal_id !== expectedId || !Array.isArray(history.events) || history.events.length > 100 ||
      typeof history.truncated !== "boolean" || typeof history.historical_baseline_recorded !== "boolean" ||
      (history.older_cursor !== null && (!Number.isSafeInteger(history.older_cursor) || Number(history.older_cursor) < 1))) {
    throw new Error("Proposal history is invalid.");
  }
  const events: WorkforceProposalHistory["events"] = history.events.map((item: unknown) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) throw new Error("Proposal history event is invalid.");
    const row = item as Record<string, unknown>;
    const kind = row.kind;
    const base = ["id", "kind", "created"];
    const expected = kind === "generated" ? [...base, "evidence", "evidence_sha256"] :
      kind === "refreshed" || kind === "reopened" ? [...base, "evidence", "evidence_sha256", "previous_evidence_sha256", "approval_revoked"] :
      kind === "approved" ? [...base, "evidence_sha256", ...("trial_review_sha256" in row ? ["trial_review_sha256"] : []),
        ...("trial_tradeoff_acknowledgements" in row ? ["trial_tradeoff_acknowledgements"] : [])] :
      kind === "withdrawn" ? [...base, "evidence_sha256"] :
      kind === "rejected" ? [...base, "evidence_sha256", ...("reason_category" in row ? ["reason_category"] : [])] :
      kind === "applied" ? [...base, "evidence_sha256", "applied_revision"] :
      kind === "rolled_back" ? [...base, "applied_revision", ...("restored_revision" in row ? ["restored_revision"] : [])] : [];
    if (!expected.length || !exactKeys(row, expected) || !Number.isSafeInteger(row.id) || Number(row.id) < 1 || typeof row.created !== "number" ||
        !Number.isFinite(row.created) || row.created < 0 ||
        ("evidence_sha256" in row && !digest(row.evidence_sha256)) ||
        ("previous_evidence_sha256" in row && !digest(row.previous_evidence_sha256)) ||
        ("applied_revision" in row && !digest(row.applied_revision)) ||
        ("restored_revision" in row && !digest(row.restored_revision)) ||
        ("trial_review_sha256" in row && !digest(row.trial_review_sha256)) ||
        ("trial_tradeoff_acknowledgements" in row && (!digest(row.trial_review_sha256) ||
          !Array.isArray(row.trial_tradeoff_acknowledgements) || !row.trial_tradeoff_acknowledgements.length ||
          JSON.stringify(row.trial_tradeoff_acknowledgements) !== JSON.stringify(
            ["quality", "duration", "tokens"].filter(key => (row.trial_tradeoff_acknowledgements as unknown[]).includes(key))))) ||
        ((kind === "refreshed" || kind === "reopened") && typeof row.approval_revoked !== "boolean") ||
        (kind === "rejected" && "reason_category" in row && !["unsafe_instruction", "insufficient_evidence", "wrong_role", "not_useful"].includes(String(row.reason_category)))) {
      throw new Error("Proposal history event is invalid.");
    }
    let evidence: WorkforceProposalHistory["events"][number]["evidence"];
    if (kind === "generated" || kind === "refreshed" || kind === "reopened") {
      if (!row.evidence || typeof row.evidence !== "object" || Array.isArray(row.evidence)) {
        throw new Error("Proposal history aggregate is invalid.");
      }
      const source = row.evidence as Record<string, unknown>;
      const evidenceKeys = ["signal", "source_revision", "settled_tasks", "failed_tasks", "failed_rate",
          "average_settled_attempts", "average_duration_seconds", "duration_samples", "average_user_rating",
          "rating_count", "low_rating_signal", "average_provider_reported_tokens",
          "provider_reported_token_samples", "comparison_note"];
      const optionalDigests = ["sampled_task_ids_sha256", "rating_corrections_sha256", "provider_model_fingerprint"];
      if (!exactKeys(source, [...evidenceKeys, ...optionalDigests.filter(key => Object.hasOwn(source, key)),
            ...(Object.hasOwn(source, "token_regression") ? ["token_regression"] : [])]) ||
          (source.signal === "token_regression" ? !isTokenRegressionEvidence(source.token_regression) : Object.hasOwn(source, "token_regression")) ||
          optionalDigests.some(key => Object.hasOwn(source, key) && !digest(source[key]) &&
            !(key === "provider_model_fingerprint" && source[key] === null)) ||
          !["repeated_failures", "retry_pressure", "low_user_ratings", "token_regression"].includes(String(source.signal)) ||
          !digest(source.source_revision) || source.comparison_note !==
            "Observational baseline; task mix and provider conditions are uncontrolled." ||
          typeof source.low_rating_signal !== "boolean" ||
          !count(source.settled_tasks) || !count(source.failed_tasks) || !count(source.duration_samples) ||
          !count(source.rating_count) || !count(source.provider_reported_token_samples) ||
          Number(source.failed_tasks) > Number(source.settled_tasks) ||
          !measurement(source.failed_rate) || !measurement(source.average_settled_attempts) ||
          !measurement(source.average_duration_seconds) || !measurement(source.average_user_rating) ||
          !measurement(source.average_provider_reported_tokens)) {
        throw new Error("Proposal history aggregate is invalid.");
      }
      evidence = {
        settled_tasks: source.settled_tasks as number,
        failed_tasks: source.failed_tasks as number,
        rating_count: source.rating_count as number,
        average_user_rating: source.average_user_rating as number | null,
        duration_samples: source.duration_samples as number,
        average_duration_seconds: source.average_duration_seconds as number | null,
        provider_reported_token_samples: source.provider_reported_token_samples as number,
        average_provider_reported_tokens: source.average_provider_reported_tokens as number | null,
      };
    }
    return {
      id: row.id as number,
      kind: kind as WorkforceProposalHistory["events"][number]["kind"],
      created: row.created as number,
      ...(digest(row.evidence_sha256) ? { evidence_sha256: row.evidence_sha256 } : {}),
      ...(digest(row.previous_evidence_sha256) ? { previous_evidence_sha256: row.previous_evidence_sha256 } : {}),
      ...(typeof row.approval_revoked === "boolean" ? { approval_revoked: row.approval_revoked } : {}),
      ...(typeof row.reason_category === "string" ? { reason_category: row.reason_category as WorkforceProposalHistory["events"][number]["reason_category"] } : {}),
      ...(digest(row.applied_revision) ? { applied_revision: row.applied_revision } : {}),
      ...(digest(row.restored_revision) ? { restored_revision: row.restored_revision } : {}),
      ...(digest(row.trial_review_sha256) ? { trial_review_sha256: row.trial_review_sha256 } : {}),
      ...(Array.isArray(row.trial_tradeoff_acknowledgements) ?
        { trial_tradeoff_acknowledgements: row.trial_tradeoff_acknowledgements as Array<"quality" | "duration" | "tokens"> } : {}),
      ...(evidence ? { evidence } : {}),
    };
  });
  if (events.some((event, index) => index && events[index - 1].id >= event.id) ||
      (history.truncated && (events.length !== 100 || history.older_cursor !== events[0]?.id)) ||
      (!history.truncated && history.older_cursor !== null)) throw new Error("Proposal history cursor is invalid.");
  return { proposal_id: expectedId, truncated: history.truncated as boolean,
           older_cursor: history.older_cursor as number | null,
           historical_baseline_recorded: history.historical_baseline_recorded as boolean, events };
}
