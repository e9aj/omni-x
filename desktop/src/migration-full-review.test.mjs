import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-full-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { migrationFullReviewPage, migrationFullReviewPagesShown } = module.exports;

const short = "# Synthetic reviewed note\n\nExact source footer";
assert.deepEqual(migrationFullReviewPage(short, 0), { text: short, page: 0, pages: 1, from: 1, to: short.length, total: short.length });
assert.equal(migrationFullReviewPagesShown(short, 0), true);

const long = "a".repeat(7_999) + "😀" + "b".repeat(8_000) + "\nSource SHA-256: `fixture`";
const first = migrationFullReviewPage(long, 0);
const second = migrationFullReviewPage(long, 1);
const third = migrationFullReviewPage(long, 2);
assert.equal(first.pages, 3);
assert.equal(first.text.endsWith("😀"), true);
assert.equal(second.text.startsWith("b"), true);
assert.equal(first.text + second.text + third.text, long);
assert.equal(third.text.includes("Source SHA-256"), true);
assert.equal(migrationFullReviewPagesShown(long, 0), false);
assert.equal(migrationFullReviewPagesShown(long, 1), false);
assert.equal(migrationFullReviewPagesShown(long, 2), true);
assert.equal(migrationFullReviewPagesShown(long, 99), false);
assert.equal(migrationFullReviewPage(long, 99).page, 2);
assert.equal(migrationFullReviewPagesShown("", 0), false);
console.log("migration full-note page review checks passed");
