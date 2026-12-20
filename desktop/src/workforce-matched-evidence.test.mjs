import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-matched-evidence.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireMatchedPage } = module.exports;
const hash = "a".repeat(64), id = "b".repeat(36);
const expected = { proposalId: id, comparison: "applied", leftRevision: hash, rightRevision: "c".repeat(64),
  matched: { matched_per_side: 3, baseline_excluded: 0, candidate_excluded: 1, review_sha256: hash, sample_sha256: hash }, offset: 0 };
const observation = (c) => ({ id: c.repeat(36), failed: false, duration: 1, rating: null, tokens: 12 });
const page = { proposal_id: id, comparison: "applied", left_revision: hash, right_revision: expected.rightRevision,
  review_sha256: hash, sample_sha256: hash, pair_count: 3, offset: 0, next_offset: null,
  coverage: { left: { unusable_metadata: 0, no_matching_scope: 0, surplus_in_scope: 0 },
    right: { unusable_metadata: 0, no_matching_scope: 1, surplus_in_scope: 0 } },
  provenance: "exact_matched_observation_metadata_no_task_content",
  pairs: ["d", "f", "1"].map((c, i) => ({ scope_sha256: hash,
    scope: { tools: ["read_file"], route_sha256: hash, endpoint_scope_sha256: hash, requested_model_sha256: null, assignment_match: "exact_saved_assignment" },
    left: observation(c), right: observation(String(i + 4)) })) };
assert.equal(requireMatchedPage(page, expected), page);
assert.equal(requireMatchedPage({ ...page, comparison: "candidate" }, { ...expected, comparison: "candidate" }).comparison, "candidate");
assert.throws(() => requireMatchedPage({ ...page, comparison: "candidate" }, expected));
for (const changed of [{ review_sha256: "e".repeat(64) }, { right_revision: hash }, { offset: 10 },
  { next_offset: 10 }, { pairs: page.pairs.slice(1) }, { comparison: "restored" },
  { coverage: { ...page.coverage, right: { ...page.coverage.right, no_matching_scope: 0 } } },
  { pairs: [page.pairs[0], page.pairs[0], page.pairs[2]] },
  { pairs: [{ ...page.pairs[0], scope: { ...page.pairs[0].scope, tools: ["run_command"] } }, ...page.pairs.slice(1)] },
  { pairs: [{ ...page.pairs[0], scope: { ...page.pairs[0].scope, requested_model_sha256: "invalid" } }, ...page.pairs.slice(1)] },
  { pairs: [{ ...page.pairs[0], scope: { ...page.pairs[0].scope, endpoint_scope_sha256: "invalid" } }, ...page.pairs.slice(1)] },
  { pairs: [{ ...page.pairs[0], scope: { ...page.pairs[0].scope, assignment_match: "unverified" } }, ...page.pairs.slice(1)] },
  { pairs: [{ ...page.pairs[0], scope: { ...page.pairs[0].scope, tools: [] } }, ...page.pairs.slice(1)] },
  { pairs: [{ ...page.pairs[0], left: { ...page.pairs[0].left, tokens: -1 } }, ...page.pairs.slice(1)] }]) {
  assert.throws(() => requireMatchedPage({ ...page, ...changed }, expected));
}
