import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./screen-text-comparison.ts", import.meta.url), "utf8");
const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", output)(module, module.exports);
const { compareScreenText, filterScreenTextChanges, selectedScreenTextChanges, screenComparisonMatches, selectScreenTextChanges, screenTextSelectionMatches } = module.exports;

const review = compareScreenText("Status\r\nOld 😀\r\nStable", "Status\nNew λ\nStable");
assert.deepEqual(selectedScreenTextChanges(review.changes, [1, 0]), [
  { index: 0, change: review.changes[0] }, { index: 1, change: review.changes[1] },
]);
assert.throws(() => selectedScreenTextChanges(review.changes, [1, 1]));
assert.throws(() => selectedScreenTextChanges(review.changes, [2]));
assert.deepEqual(filterScreenTextChanges(review.changes, " NEW ", "added"), [{ index: 1, change: review.changes[1] }]);
assert.deepEqual(filterScreenTextChanges(review.changes, "", "removed"), [{ index: 0, change: review.changes[0] }]);
assert.deepEqual(filterScreenTextChanges(review.changes, "absent", "all"), []);
assert.throws(() => filterScreenTextChanges(review.changes, "x".repeat(201), "all"));
assert.throws(() => filterScreenTextChanges(review.changes, "", "invalid"));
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
const selection = selectScreenTextChanges(review, [1]);
assert.ok(selection.report.includes("New λ"));
assert.ok(!selection.report.includes("Old 😀") && !selection.report.includes("Stable"));
assert.equal(screenTextSelectionMatches(selection, review, review.baseline, review.current, [1]), true);
assert.equal(screenTextSelectionMatches(selection, review, review.baseline, "changed", [1]), false);
assert.equal(screenTextSelectionMatches(selection, review, review.baseline, review.current, [0]), false);
assert.equal(screenTextSelectionMatches({ ...selection, report: "tampered" }, review, review.baseline, review.current, [1]), false);
assert.ok(!selectScreenTextChanges({ ...review, changes: [{ kind: "added", line: 1, text: "injected" }] }, [1]).report.includes("injected"));
assert.throws(() => selectScreenTextChanges(review, []));
assert.throws(() => selectScreenTextChanges(review, [1, 1]));
assert.throws(() => selectScreenTextChanges(review, [2]));
assert.throws(() => selectScreenTextChanges({ ...review, report: "tampered" }, [1]));
assert.ok(selectScreenTextChanges(fenced, [1]).report.includes(String.fromCharCode(96).repeat(4) + "text"));
console.log("screen text comparison checks passed");
