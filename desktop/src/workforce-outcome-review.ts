import { requireAppliedMonitor, requireRestoredMonitor, type AppliedMonitor, type RestoredMonitor } from "./workforce-applied-monitor";

export type OutcomeEntry = { task_id: string; state: "completed" | "failed" | "cancelled"; attempts: number;
  duration_seconds: number | null; owner_rating: number | null; provider_reported_tokens: number | null };
export type OutcomeCohort = { sample_count: number; sample_sha256: string; review_sha256: string; sample_truncated: boolean;
  entries: OutcomeEntry[]; entries_truncated: boolean };
export type HistoricalMetrics = { settled_tasks: number; failed_tasks: number; rating_count: number;
  average_user_rating: number | null; duration_samples: number; average_duration_seconds: number | null;
  provider_reported_token_samples: number; average_provider_reported_tokens: number | null };
export type CandidateComparison = {
  status: "not_applicable" | "stale_baseline" | "unverifiable_history" | "no_historical_candidate" | "no_candidate_outcomes" | "observational";
  candidate_revision: string | null; baseline: HistoricalMetrics | null;
  candidate: (HistoricalMetrics & { sample_sha256: string; sample_truncated: boolean }) | null;
  deltas: { failure_rate: number | null; owner_rating: number | null; duration_seconds: number | null; provider_tokens: number | null } | null;
  matched: { status: "unavailable" | "insufficient" | "matched"; matched_per_side: number;
    baseline_excluded: number; candidate_excluded: number; baseline: HistoricalMetrics | null;
    candidate: HistoricalMetrics | null; sample_sha256: string | null; review_sha256: string | null; deltas: CandidateComparison["deltas"] } | null;
  token_route_comparable: boolean; provenance: string;
};
export type WorkforceOutcomeReview = { baseline: OutcomeCohort | null; follow_up: OutcomeCohort | null;
  proposal_id: string; baseline_expected_sha256: string | null; applied_revision: string | null; provenance: string;
  candidate_comparison: CandidateComparison; applied_monitor: AppliedMonitor | null; restored_monitor: RestoredMonitor | null;
  monitor_rebaseline?: { event_id: number; original_evidence_sha256: string; reviewed_evidence_sha256: string;
    review_sha256: string; signal_still_qualifies: boolean; current: boolean } | null };

function validCandidateComparison(value: unknown): value is CandidateComparison {
  if (!value || typeof value !== "object") return false;
  const c = value as CandidateComparison;
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  const count = (v: unknown, max: number) => typeof v === "number" && Number.isSafeInteger(v) && v >= 0 && v <= max;
  const metric = (v: unknown, max: number) => v === null || (typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= max);
  const signed = (v: unknown) => v === null || (typeof v === "number" && Number.isFinite(v) && Math.abs(v) <= 1e12);
  function metrics(v: HistoricalMetrics | null, max: number): boolean {
    return !!v && count(v.settled_tasks, max) && count(v.failed_tasks, v.settled_tasks) &&
      count(v.rating_count, v.settled_tasks) && metric(v.average_user_rating, 5) &&
      count(v.duration_samples, v.settled_tasks) && metric(v.average_duration_seconds, 1e12) &&
      count(v.provider_reported_token_samples, v.settled_tasks) && metric(v.average_provider_reported_tokens, 1e12);
  }
  if (!["not_applicable", "stale_baseline", "unverifiable_history", "no_historical_candidate", "no_candidate_outcomes", "observational"].includes(c.status) ||
      c.provenance !== "historical_equivalent_definition_except_revision_token_no_execution" ||
      !(c.candidate_revision === null || hash(c.candidate_revision)) || typeof c.token_route_comparable !== "boolean") return false;
  if (c.status !== "observational") return c.baseline === null && c.candidate === null && c.deltas === null && c.matched === null && !c.token_route_comparable &&
    (c.status === "no_candidate_outcomes" ? hash(c.candidate_revision) : c.candidate_revision === null);
  const m = c.matched;
  if (!m || !["unavailable", "insufficient", "matched"].includes(m.status) ||
      !count(m.matched_per_side, 100) || !count(m.baseline_excluded, 500) || !count(m.candidate_excluded, 100)) return false;
  if (m.status === "matched") {
    if (m.matched_per_side < 3 || !metrics(m.baseline, 100) || !metrics(m.candidate, 100) ||
        m.baseline?.settled_tasks !== m.matched_per_side || m.candidate?.settled_tasks !== m.matched_per_side ||
        !hash(m.sample_sha256) || !hash(m.review_sha256) || !m.deltas || !signed(m.deltas.failure_rate) || !signed(m.deltas.owner_rating) ||
        !signed(m.deltas.duration_seconds) || !signed(m.deltas.provider_tokens)) return false;
  } else if (m.baseline !== null || m.candidate !== null || m.deltas !== null || m.sample_sha256 !== null || m.review_sha256 !== null ||
             (m.status === "insufficient" && m.matched_per_side >= 3)) return false;
  return hash(c.candidate_revision) && metrics(c.baseline, 500) && metrics(c.candidate, 100) &&
    !!c.candidate && hash(c.candidate.sample_sha256) && typeof c.candidate.sample_truncated === "boolean" &&
    !!c.deltas && signed(c.deltas.failure_rate) && signed(c.deltas.owner_rating) &&
    signed(c.deltas.duration_seconds) && signed(c.deltas.provider_tokens) &&
    (c.token_route_comparable || c.deltas.provider_tokens === null);
}

export function requireWorkforceOutcomeReview(value: unknown, appliedRevision: string | null, proposalId: string): WorkforceOutcomeReview {
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  const number = (v: unknown, max: number) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= max;
  const integer = (v: unknown, max: number) => number(v, max) && Number.isSafeInteger(v);
  function cohort(item: unknown, max: number): item is OutcomeCohort {
    if (!item || typeof item !== "object") return false;
    const c = item as OutcomeCohort;
    return integer(c.sample_count, max) && hash(c.sample_sha256) && hash(c.review_sha256) && typeof c.sample_truncated === "boolean" &&
      Array.isArray(c.entries) && c.entries.length === Math.min(c.sample_count, 20) &&
      c.entries_truncated === (c.sample_count > 20) && new Set(c.entries.map((entry) => entry?.task_id)).size === c.entries.length &&
      c.entries.every((e) => e && typeof e.task_id === "string" && /^[a-f0-9-]{36}$/.test(e.task_id) &&
        ["completed", "failed", "cancelled"].includes(e.state) && integer(e.attempts, 1_000_000) &&
        (e.duration_seconds === null || number(e.duration_seconds, 1e12)) &&
        (e.owner_rating === null || (integer(e.owner_rating, 5) && e.owner_rating >= 1)) &&
        (e.provider_reported_tokens === null || integer(e.provider_reported_tokens, 1e12)));
  }
  if (!value || typeof value !== "object") throw new Error("Outcome review is unavailable.");
  const r = value as WorkforceOutcomeReview;
  const applied = requireAppliedMonitor(r.applied_monitor, appliedRevision);
  requireRestoredMonitor(r.restored_monitor, applied);
  const b = r.monitor_rebaseline;
  if (b != null && (!appliedRevision || !Number.isSafeInteger(b.event_id) || b.event_id < 1 ||
      !hash(b.original_evidence_sha256) || !hash(b.reviewed_evidence_sha256) || !hash(b.review_sha256) ||
      typeof b.signal_still_qualifies !== "boolean" || typeof b.current !== "boolean")) throw new Error("Monitoring baseline is invalid.");
  if (!/^[a-f0-9-]{36}$/.test(proposalId) || r.proposal_id !== proposalId ||
      r.provenance !== "bounded_local_outcome_metadata_no_task_content_or_execution" || r.applied_revision !== appliedRevision ||
      !validCandidateComparison(r.candidate_comparison) ||
      !(r.baseline_expected_sha256 === null || hash(r.baseline_expected_sha256)) ||
      !(r.baseline === null || (cohort(r.baseline, 500) && r.baseline.sample_sha256 === r.baseline_expected_sha256)) ||
      !(r.follow_up === null || (appliedRevision !== null && cohort(r.follow_up, 100)))) {
    throw new Error("Outcome review does not match the saved proposal.");
  }
  return r;
}

export type OutcomePage = { proposal_id: string; cohort: "baseline" | "follow_up"; offset: number; sample_count: number;
  sample_sha256: string; review_sha256: string; entries: OutcomeEntry[]; next_offset: number | null };

export function requireOutcomePage(value: unknown, review: WorkforceOutcomeReview, cohort: OutcomePage["cohort"], offset: number): OutcomePage {
  const sample = review[cohort];
  if (!value || typeof value !== "object" || !sample || !Number.isSafeInteger(offset) || offset < 0 || offset % 20 || offset >= sample.sample_count) throw new Error("Outcome page is unavailable.");
  const page = value as OutcomePage;
  const end = Math.min(offset + 20, sample.sample_count);
  if (page.proposal_id !== review.proposal_id || page.cohort !== cohort || page.offset !== offset ||
      page.sample_count !== sample.sample_count || page.sample_sha256 !== sample.sample_sha256 || page.review_sha256 !== sample.review_sha256 ||
      page.next_offset !== (end < sample.sample_count ? end : null) || !Array.isArray(page.entries) || page.entries.length !== end - offset ||
      new Set(page.entries.map((entry) => entry?.task_id)).size !== page.entries.length ||
      !page.entries.every((e) => e && typeof e.task_id === "string" && /^[a-f0-9-]{36}$/.test(e.task_id) &&
        ["completed", "failed", "cancelled"].includes(e.state) && Number.isSafeInteger(e.attempts) && e.attempts >= 0 && e.attempts <= 1_000_000 &&
        (e.duration_seconds === null || typeof e.duration_seconds === "number" && Number.isFinite(e.duration_seconds) && e.duration_seconds >= 0 && e.duration_seconds <= 1e12) &&
        (e.owner_rating === null || Number.isSafeInteger(e.owner_rating) && e.owner_rating >= 1 && e.owner_rating <= 5) &&
        (e.provider_reported_tokens === null || Number.isSafeInteger(e.provider_reported_tokens) && e.provider_reported_tokens >= 0 && e.provider_reported_tokens <= 1e12))) throw new Error("Outcome page changed. Reload the comparison.");
  return page;
}
