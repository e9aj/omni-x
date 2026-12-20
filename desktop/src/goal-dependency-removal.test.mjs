import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", output)(module, module.exports, id => {
    if (!(id in dependencies)) throw new Error(`Unexpected import ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const impact = load("goal-dependency-impact");
const { removableGoalLinks, previewGoalLinkRemoval, matchesGoalLinkRemoval } =
  load("goal-dependency-removal", { "./goal-dependency-impact": impact });
const step = (id, depends_on = []) => ({ id, title: `Milestone ${id}`, state: "pending", attempts: 0, depends_on });
const steps = [step("a"), step("b"), step("c"), step("d"), step("e", ["a"]), step("f", ["e"]), step("g", ["f"])];
steps[0].state = "accepted";
assert.deepEqual(removableGoalLinks(steps, 0), [
  { target: "e", source: "a" }, { target: "f", source: "e" }, { target: "g", source: "f" },
]);
const review = previewGoalLinkRemoval(steps, 0, "e", "a");
assert.deepEqual(review.dependencies, ["a"]);
assert.deepEqual(review.handoffs.map(item => item.id), ["e", "f", "g"]);
assert.ok(review.handoffs[0].before.some(item => item.stepId === "a" && item.relation === "direct"));
assert.ok(!review.handoffs[0].after.some(item => item.stepId === "a"));
assert.ok(review.handoffs[1].before.some(item => item.stepId === "a" && item.relation === "transitive"));
assert.equal(matchesGoalLinkRemoval(review, steps, 0), true);
assert.equal(matchesGoalLinkRemoval(review, steps, 1), false);
assert.equal(matchesGoalLinkRemoval(review, steps.map(s => s.id === "b" ? { ...s, title: "Changed" } : s), 0), false);
assert.equal(matchesGoalLinkRemoval(review, steps.map(s => s.id === "e" ? { ...s, attempts: 1 } : s), 0), false);
assert.deepEqual(steps[4].depends_on, ["a"]);
assert.throws(() => previewGoalLinkRemoval(steps, 0, "e", "missing"));
assert.throws(() => previewGoalLinkRemoval(steps, 4, "e", "a"));
assert.throws(() => removableGoalLinks([step("a", ["b"]), step("b")], 0));
assert.throws(() => removableGoalLinks(steps, -1));
console.log("Goal dependency removal review checks passed");
