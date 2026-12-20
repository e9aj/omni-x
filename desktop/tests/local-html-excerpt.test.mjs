import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const load = (name, require = () => { throw Error("Unexpected import"); }) => {
  const source = readFileSync(new URL(`../src/${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, require);
  return module.exports;
};
const review = load("local-html-review");
const { previewLocalHtmlExcerpt: preview, localHtmlExcerptMatches: matches } = load("local-html-excerpt", () => review);
const source = { source_sha256: "a".repeat(64), source_bytes: 100, text: "First\r\nSelected 😀 text\r\nLast",
  text_limited: false, outline: [], outline_limited: false, forms: [], forms_limited: false };
const display = source.text.replace(/\r\n?/g, "\n");
const start = display.indexOf("Selected"), end = display.indexOf("\nLast");

test("reviewed snapshot produces an exact inert draft without source metadata", () => {
  const draft = preview(source, start, end);
  assert.ok(draft.report.includes("Selected 😀 text"));
  assert.ok(!draft.report.includes(source.source_sha256));
  assert.ok(matches(draft, source, start, end));
  assert.equal(matches(draft, { ...source, text: source.text + " changed" }, start, end), false);
  assert.equal(matches(draft, { ...source, source_sha256: "b".repeat(64) }, start, end), false);
  assert.equal(matches(draft, { ...source, text_limited: true }, start, end), false);
  assert.equal(matches({ ...draft, report: "altered" }, source, start, end), false);
  assert.equal(matches(draft, source, start + 1, end), false);
});

test("selection limits, Unicode boundaries and Markdown fences are enforced", () => {
  assert.throws(() => preview(source, display.indexOf("😀") + 1, end));
  assert.throws(() => preview({ ...source, text: "x".repeat(8001) }, 0, 8001));
  assert.throws(() => preview({ ...source, source_sha256: "invalid" }, 0, 1));
  const tick = String.fromCharCode(96);
  assert.ok(preview({ ...source, text: tick.repeat(3), text_limited: true }, 0, 3).report
    .includes(tick.repeat(4) + "text"));
  assert.match(preview({ ...source, text_limited: true }, start, end).report, /text was limited/);
});
