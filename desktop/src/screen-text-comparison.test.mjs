import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./screen-text-comparison.ts", import.meta.url), "utf8");
const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", output)(module, module.exports);
const { compareScreenText, screenComparisonMatches } = module.exports;

const review = compareScreenText("Status\r\nOld 😀\r\nStable", "Status\nNew λ\nStable");
assert.deepEqual(review.changes, [{ kind: "removed", line: 2, text: "Old 😀" }, { kind: "added", line: 2, text: "New λ" }]);
assert.equal(review.unchanged, 2);
assert.equal(screenComparisonMatches(review, review.baseline, review.current), true);
assert.equal(screenComparisonMatches(review, review.baseline, "changed"), false);
assert.equal(screenComparisonMatches({ ...review, report: "tampered" }, review.baseline, review.current), false);
assert.deepEqual(compareScreenText("A\nA\nB", "A\nB\nA").changes.map((item) => item.kind), ["removed", "added"]);
assert.equal(compareScreenText("same", "same").changes.length, 0);
const fenced = compareScreenText("old ``` text", "new ``` text");
assert.ok(fenced.report.includes("````text\n"));
assert.throws(() => compareScreenText("", "new"));
assert.throws(() => compareScreenText("a".repeat(20_001), "new"));
assert.throws(() => compareScreenText(Array(201).fill("x").join("\n"), "new"));
console.log("screen text comparison checks passed");
