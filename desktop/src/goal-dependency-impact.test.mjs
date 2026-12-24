import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./goal-dependency-impact.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { goalDependencyImpact: impact } = module.exports;
const steps = [{ id: "a" }, { id: "b", depends_on: ["a"] }, { id: "c" },
  { id: "d", depends_on: ["b", "a"] }, { id: "e", depends_on: ["d", "c"] }];
assert.deepEqual(impact(steps, "a"), [
  { stepId: "b", path: ["a", "b"], direct: true },
  { stepId: "d", path: ["a", "d"], direct: true },
  { stepId: "e", path: ["a", "d", "e"], direct: false },
]);
assert.deepEqual(impact(steps, "c"), [{ stepId: "e", path: ["c", "e"], direct: true }]);
assert.deepEqual(impact(steps, "e"), []);
assert.deepEqual(impact([{ id: "a" }, { id: "b" }], "a"), []);
for (const invalid of [[], [{ id: "a" }, { id: "a" }], [{ id: "a", depends_on: ["a"] }],
  [{ id: "a", depends_on: ["b"] }, { id: "b" }], [{ id: "a" }, { id: "b", depends_on: ["a", "a"] }],
  [{ id: "a" }, { id: "b", depends_on: null }], Array.from({ length: 11 }, (_, i) => ({ id: String(i) }))]) {
  assert.throws(() => impact(invalid, "a"));
}
assert.throws(() => impact(steps, "missing"));
console.log("goal dependency impact checks passed");

const { goalDependencyHandoff: handoff } = module.exports;
const { goalDependencyNeighbours: neighbours } = module.exports;
const chain = [{ id: "a" }, { id: "b", depends_on: ["a"] }, { id: "c" }, { id: "d" },
  { id: "e" }, { id: "f", depends_on: ["b", "d"] }];
assert.deepEqual(handoff(chain, "f"), [
  { stepId: "a", relation: "transitive" }, { stepId: "b", relation: "direct" },
  { stepId: "c", relation: "recent" }, { stepId: "d", relation: "direct" }, { stepId: "e", relation: "recent" },
]);
assert.deepEqual(handoff(chain, "a"), []);
assert.throws(() => handoff([{ id: "a", depends_on: ["b"] }, { id: "b" }], "b"));
assert.deepEqual(neighbours(steps, "a"), { before: [], after: ["b", "d"] });
assert.deepEqual(neighbours(steps, "d"), { before: ["b", "a"], after: ["e"] });
assert.deepEqual(neighbours(steps, "e"), { before: ["d", "c"], after: [] });
assert.throws(() => neighbours([{ id: "a", depends_on: ["b"] }, { id: "b" }], "b"));
