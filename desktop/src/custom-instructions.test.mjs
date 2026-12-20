import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./custom-instructions.ts", import.meta.url), "utf8");
const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", output)(module, module.exports);
const { instructionScope, sameInstructionScope, sameInstructionResolution, chatInstructionSelection } = module.exports;
assert.deepEqual(instructionScope([" Workspace ", "Project", "Team", "Agent", "Task"], 5), ["workspace", "project", "team", "agent", "task"]);
assert.deepEqual(instructionScope([], 0), []);
assert.throws(() => instructionScope(["workspace", ""], 2));
assert.throws(() => instructionScope(["../other"], 1));
assert.throws(() => instructionScope([], 6));
assert.equal(sameInstructionScope(["a"], ["a", "b"]), false);
const resolution = { scope: ["a"], resolution_sha256: "a".repeat(64), draft: "reviewed" };
assert.equal(sameInstructionResolution(resolution, { ...resolution }), true);
assert.equal(sameInstructionResolution(resolution, { ...resolution, resolution_sha256: "b".repeat(64) }), false);
assert.equal(sameInstructionResolution(resolution, { ...resolution, draft: "changed" }), false);
const reviewed = { ...resolution, entries: [
  { level: "global", scope: [], revision: 1, content: "Global" },
  { level: "workspace", scope: ["a"], revision: 2, content: "Workspace" },
] };
assert.deepEqual(chatInstructionSelection(reviewed, ["a"]), { scope: ["a"], resolution_sha256: "a".repeat(64) });
assert.throws(() => chatInstructionSelection(reviewed, ["b"]));
assert.throws(() => chatInstructionSelection({ ...reviewed, draft: "" }, ["a"]));
assert.throws(() => chatInstructionSelection({ ...reviewed, entries: [reviewed.entries[0]] }, ["a"]));
assert.throws(() => chatInstructionSelection({ ...reviewed, resolution_sha256: "bad" }, ["a"]));
console.log("custom instruction scope checks passed");
