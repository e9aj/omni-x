import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", script)(module, module.exports);
  return module.exports;
}

const { extractExplicitMeetingActions } = load("./meeting-explicit-actions.ts");
assert.deepEqual(extractExplicitMeetingActions("Actions:\n- Review fixture\n- Review fixture\n\nAction: Check results"), ["Review fixture", "Check results"]);
assert.deepEqual(extractExplicitMeetingActions("A discussion without commitments."), []);
assert.deepEqual(extractExplicitMeetingActions("x".repeat(20_001)), []);

const { analyseWritingSample } = load("./writing-style-analysis.ts");
assert.throws(() => analyseWritingSample("Too short."));
const sample = "We review the local fixture before making a decision. We record the result and check the next step carefully again.";
const observation = analyseWritingSample(sample);
assert.ok(observation.wordCount >= 20);
assert.equal(observation.profile.version, 1);
assert.ok(!JSON.stringify(observation).includes(sample));
console.log("Deferred local voice and writing tools passed");
