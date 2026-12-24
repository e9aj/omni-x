import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";

const require = createRequire(import.meta.url), cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const loaded = { exports: {} };
  new Function("module", "exports", "require", script)(loaded, loaded.exports,
    path => path.startsWith("./") ? load(path.slice(2).replace(/\.ts$/u, "")) : require(path));
  cache.set(name, loaded.exports); return loaded.exports;
}
const { prepareScreenDescription: prepare, reviewedScreenDescription: reviewed,
  reviewedScreenShortAlternative: shortAlternative, reviewedScreenDescriptionSensitiveCounts: sensitiveCounts } = load("screen-accessible-description");
const fields = { summary: "A line chart", detail: "The series rises from 2 to 5. <script> is a label.", order: "Read title\r\nRead axes\r\nRead values" };

test("creates a text-only, escaped alternative with ordered steps", () => {
  const result = prepare(7, fields);
  assert.match(result.markdown, /## Short alternative/);
  assert.match(result.markdown, /&lt;script&gt;/);
  assert.match(result.markdown, /1\. Read title\n2\. Read axes\n3\. Read values/);
  assert.match(result.markdown, /No image is included/);
  assert.equal(reviewed(result, 7, fields), result.markdown);
  assert.doesNotMatch(result.markdown, /<script>/);
});

test("changed screenshot, text or forged preview cannot be staged", () => {
  const result = prepare(7, fields);
  assert.throws(() => reviewed(result, 8, fields), /changed/);
  assert.throws(() => reviewed(result, 7, { ...fields, detail: "Changed" }), /changed/);
  assert.throws(() => reviewed({ ...result, markdown: "changed" }, 7, fields), /changed/);
});

test("plain-text alternative requires the exact reviewed revision and fields", () => {
  const input = { ...fields, summary: "  Chart [A] & B  " };
  const result = prepare(7, input);
  assert.equal(shortAlternative(result, 7, input), "Chart [A] & B");
  assert.throws(() => shortAlternative(result, 8, input), /changed/);
  assert.throws(() => shortAlternative(result, 7, { ...input, summary: "Different" }), /changed/);
  assert.throws(() => shortAlternative({ ...result, markdown: "Forged" }, 7, input), /changed/);
});

test("reports only heuristic counts for the exact current description and rejects stale review", () => {
  const input = { ...fields, detail: "Contact alice@example.test, password=secret-value" };
  const result = prepare(7, input);
  assert.deepEqual(sensitiveCounts(result, 7, input), { email: 1, credential: 1, token: 0 });
  assert.throws(() => sensitiveCounts(result, 8, input), /changed/);
  assert.throws(() => sensitiveCounts(result, 7, { ...input, detail: "Changed" }), /changed/);
});

test("rejects malformed, hidden and oversized descriptions without including source pixels", () => {
  for (const patch of [{ summary: "" }, { detail: " " }, { summary: "x".repeat(161) },
    { detail: "x".repeat(2001) }, { detail: "hidden\u202e text" }, { order: Array(11).fill("step").join("\n") },
    { order: "x".repeat(251) }, { summary: "two\nlines" }]) assert.throws(() => prepare(7, { ...fields, ...patch }));
  assert.throws(() => prepare(-1, fields));
  assert.doesNotMatch(prepare(0, { ...fields, order: "" }).markdown, /Suggested reading order/);
});
