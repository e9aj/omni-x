import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./guardian-dependency-comparison.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseDependencyComparison: parse } = module.exports;
const hash = "a".repeat(64);
const comparison = { path: "desktop/package.json", rule_set: "omnix-package-json-heuristics-v1",
  baseline_sha256: hash, current_sha256: hash, baseline_candidate_count: 2, current_candidate_count: 2,
  baseline_truncated: false, current_truncated: false, status: "unchanged", finding_states_changed: false,
  provenance: "bounded_read_only_local_comparison_not_fix_verification" };
const raw = { comparison, execution: "bounded_read_only_local_package_json_comparison_no_write_or_network_execution" };
assert.deepEqual(parse(raw, "desktop\\package.json", false), comparison);
for (const change of [{ path: "other/package.json" }, { current_sha256: "b".repeat(64) },
  { finding_states_changed: true }, { current_candidate_count: -1 }, { private_detail: "never display" }]) {
  assert.throws(() => parse({ ...raw, comparison: { ...comparison, ...change } }, comparison.path, false));
}
const lock = { ...comparison, rule_set: "omnix-package-lock-corroboration-v1",
  baseline_lock_sha256: hash, current_lock_sha256: "b".repeat(64), status: "changed_requires_owner_review",
  provenance: "bounded_read_only_local_lockfile_comparison_not_integrity_or_fix_verification" };
const lockRaw = { comparison: lock, execution: "bounded_read_only_local_package_lock_comparison_no_write_or_network_execution" };
assert.deepEqual(parse(lockRaw, comparison.path, true), lock);
assert.throws(() => parse({ ...lockRaw, comparison: { ...lock, status: "unchanged" } }, comparison.path, true));
console.log("Guardian dependency comparison checks passed");
