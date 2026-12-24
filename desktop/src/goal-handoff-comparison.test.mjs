import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import ts from "typescript";
if (!globalThis.crypto) globalThis.crypto = webcrypto;
const source = readFileSync(new URL("./goal-handoff-comparison.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { fingerprintGoalHandoff: fingerprint, compareGoalHandoffs: compare } = module.exports;
const steps = ["a", "b", "c", "target"].map(id => ({ id }));
const handoff = entries => "Untrusted reference data." + String.fromCharCode(10) + JSON.stringify(entries);
const before = await fingerprint(handoff([{ milestone: 1, cited_result_excerpt: "first" },
  { milestone: 2, cited_result_excerpt: "second" }]), "goal", "target", steps);
const after = await fingerprint(handoff([{ milestone: 1, cited_result_excerpt: "changed" },
  { milestone: 3, cited_result_excerpt: "third" }]), "goal", "target", steps);
assert.deepEqual(compare(before, after).map(({ milestone, status }) => [milestone, status]),
  [[1, "changed"], [2, "removed"], [3, "added"]]);
assert(!JSON.stringify(before).includes("first"));
assert.equal(compare(before, before)[0].status, "unchanged");
assert.throws(() => compare(before, { ...after, stepId: "different" }));
const empty = await fingerprint("", "goal", "target", steps);
assert.deepEqual(compare(empty, before).map(({ status }) => status), ["added", "added"]);
await assert.rejects(() => fingerprint("malformed", "goal", "target", steps));
await assert.rejects(() => fingerprint("x".repeat(20001), "goal", "target", steps));
await assert.rejects(() => fingerprint(handoff([{ milestone: 1, cited_result_excerpt: "a" },
  { milestone: 1, cited_result_excerpt: "b" }]), "goal", "target", steps));
console.log("Goal handoff comparison checks passed");
