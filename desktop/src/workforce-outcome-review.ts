export type OutcomeEntry = { task_id: string; state: "completed" | "failed" | "cancelled"; attempts: number;
  duration_seconds: number | null; owner_rating: number | null; provider_reported_tokens: number | null };
export type OutcomeCohort = { sample_count: number; sample_sha256: string; review_sha256: string; sample_truncated: boolean;
  entries: OutcomeEntry[]; entries_truncated: boolean };
export type WorkforceOutcomeReview = { baseline: OutcomeCohort | null; follow_up: OutcomeCohort | null;
  proposal_id: string; baseline_expected_sha256: string | null; applied_revision: string | null; provenance: string };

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
  if (!/^[a-f0-9-]{36}$/.test(proposalId) || r.proposal_id !== proposalId ||
      r.provenance !== "bounded_local_outcome_metadata_no_task_content_or_execution" || r.applied_revision !== appliedRevision ||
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
