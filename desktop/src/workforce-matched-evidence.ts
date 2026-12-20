import type { AppliedMonitor } from "./workforce-applied-monitor";

export type Matched = NonNullable<AppliedMonitor["matched"]>;
export type Observation = { id: string; failed: boolean; duration: number | null; rating: number | null; tokens: number };
type Scope = { tools: string[]; route_sha256: string; endpoint_scope_sha256: string; requested_model_sha256: string | null; assignment_match: "exact_saved_assignment" };
type Pair = { scope_sha256: string; scope: Scope; left: Observation; right: Observation };
type CoverageSide = { unusable_metadata: number; no_matching_scope: number; surplus_in_scope: number };
export type Page = { proposal_id: string; comparison: "candidate" | "applied" | "restored"; left_revision: string; right_revision: string;
  review_sha256: string; sample_sha256: string; pair_count: number; offset: number; next_offset: number | null;
  pairs: Pair[]; coverage: { left: CoverageSide; right: CoverageSide }; provenance: string };

export function requireMatchedPage(value: unknown, expected: {
  proposalId: string; comparison: Page["comparison"]; leftRevision: string; rightRevision: string;
  matched: Matched; offset: number;
}): Page {
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  const id = (v: unknown) => typeof v === "string" && /^[a-f0-9-]{36}$/.test(v);
  const number = (v: unknown, max: number) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= max;
  const observation = (v: Observation) => !!v && id(v.id) && typeof v.failed === "boolean" &&
    (v.duration === null || number(v.duration, 1e12)) &&
    (v.rating === null || number(v.rating, 5) && Number.isInteger(v.rating) && v.rating >= 1) &&
    number(v.tokens, 1e12) && Number.isSafeInteger(v.tokens) && v.tokens > 0;
  const tools = ["list_directory", "read_file", "search_text", "write_file"];
  const scope = (v: Scope) => !!v && Object.keys(v).sort().join(",") === "assignment_match,endpoint_scope_sha256,requested_model_sha256,route_sha256,tools" &&
    v.assignment_match === "exact_saved_assignment" && hash(v.route_sha256) && hash(v.endpoint_scope_sha256) && (v.requested_model_sha256 === null || hash(v.requested_model_sha256)) &&
    Array.isArray(v.tools) && v.tools.length <= tools.length && v.tools.every((tool, index) =>
      tools.includes(tool) && (index === 0 || v.tools[index - 1] < tool));
  const coverage = (v: CoverageSide, excluded: number) => !!v &&
    Object.keys(v).sort().join(",") === "no_matching_scope,surplus_in_scope,unusable_metadata" &&
    Object.values(v).every((count) => Number.isSafeInteger(count) && count >= 0 && count <= 500) &&
    v.unusable_metadata + v.no_matching_scope + v.surplus_in_scope === excluded;
  if (!value || typeof value !== "object") throw new Error("Matched evidence is unavailable.");
  const p = value as Page;
  const count = expected.matched.matched_per_side;
  if (p.proposal_id !== expected.proposalId || p.comparison !== expected.comparison ||
      p.left_revision !== expected.leftRevision || p.right_revision !== expected.rightRevision ||
      !hash(p.review_sha256) || p.review_sha256 !== expected.matched.review_sha256 ||
      !hash(p.sample_sha256) || p.sample_sha256 !== expected.matched.sample_sha256 ||
      p.pair_count !== count || count < 3 || count > 100 || p.offset !== expected.offset ||
      !Number.isInteger(p.offset) || p.offset < 0 || p.offset >= count || p.offset % 10 !== 0 ||
      p.next_offset !== (p.offset + 10 < count ? p.offset + 10 : null) ||
      p.provenance !== "exact_matched_observation_metadata_no_task_content" ||
      !p.coverage || !coverage(p.coverage.left, expected.matched.baseline_excluded) ||
      !coverage(p.coverage.right, expected.matched.candidate_excluded) ||
      !Array.isArray(p.pairs) || p.pairs.length !== Math.min(10, count - p.offset) ||
      !p.pairs.every(pair => pair && hash(pair.scope_sha256) && scope(pair.scope) && observation(pair.left) && observation(pair.right)) ||
      p.pairs.some((pair, index) => p.pairs.slice(0, index).some((other) =>
        other.scope_sha256 === pair.scope_sha256 && JSON.stringify(other.scope) !== JSON.stringify(pair.scope))) ||
      new Set(p.pairs.flatMap(pair => [pair.left.id, pair.right.id])).size !== p.pairs.length * 2) {
    throw new Error("Matched evidence changed or is invalid.");
  }
  return p;
}

