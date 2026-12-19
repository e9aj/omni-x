import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const sourceCode = readFileSync(new URL("./workflow-description-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(sourceCode, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { descriptionNodes, reviewDescriptionDraft, useReviewedDescriptionDraft } = module.exports;
const source = '1. Local text: "  hello world  "\n2. Trim previous output\n3. Replace "world" with "OMNI-X" in previous output\n4. Uppercase previous output.';
const nodes = [
  { id: "step-1", action: "text", payload: { operation: "literal", text: "  hello world  " }, depends_on: [] },
  { id: "step-2", action: "text", payload: { operation: "trim", source_step: "step-1" }, depends_on: ["step-1"] },
  { id: "step-3", action: "text", payload: { operation: "replace", source_step: "step-2", find: "world", replace: "OMNI-X" }, depends_on: ["step-2"] },
  { id: "step-4", action: "text", payload: { operation: "uppercase", source_step: "step-3" }, depends_on: ["step-3"] },
];
const response = { name: "Instruction workflow draft", definition: { nodes } };
assert.deepEqual(descriptionNodes(source), nodes);
const review = reviewDescriptionDraft(source, response);
assert.deepEqual(useReviewedDescriptionDraft(review, source), review);
assert.throws(() => useReviewedDescriptionDraft(review, source + "\nChanged"), /changed/);
assert.throws(() => reviewDescriptionDraft(source, { ...response, definition: { nodes: [{ ...nodes[0], action: "agent" }, ...nodes.slice(1)] } }), /invalid/);
assert.throws(() => reviewDescriptionDraft(source, { ...response, definition: { nodes: [nodes[0], { ...nodes[1], payload: { operation: "trim", source_step: "other" } }, ...nodes.slice(2)] } }), /invalid/);
assert.equal(descriptionNodes("Review the brief\nTrim previous output\nWrite a summary")[2].action, "agent");
for (const invalid of ["Trim previous output", "Local text: unquoted", 'Replace "x" with "y"',
  'Local text: "bad\\ud800"', 'Local text: "x"\nReplace "" with "y" in previous output']) {
  assert.throws(() => descriptionNodes(invalid));
}
assert.equal(descriptionNodes('Local text: "café \\"quoted\\" 😀\\nnext"')[0].payload.text, 'café "quoted" 😀\nnext');
console.log("Workflow description review checks passed");
