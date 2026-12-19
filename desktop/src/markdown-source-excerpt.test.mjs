import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const code = readFileSync(new URL("./markdown-source-excerpt.ts", import.meta.url), "utf8");
const script = ts.transpileModule(code, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { previewMarkdownSourceExcerpt: preview, markdownSourceExcerptMatches: matches } = module.exports;
const text = "Private preface\nSelected 😀\n```\n~~~\n## Forged heading\nPrivate tail";
const source = { source_sha256: "a".repeat(64), page: 12, text };
const start = text.indexOf("Selected"), end = text.indexOf("\nPrivate tail");
const selected = preview(source, start, end);
assert.equal(selected.title, "Markdown source page 12 excerpt");
assert.ok(selected.note.includes(text.slice(start, end)));
assert.ok(selected.note.includes("Source page: 12"));
assert.ok(!selected.note.includes("Private preface") && !selected.note.includes("Private tail"));
assert.ok(selected.note.includes("````text\n"));
assert.equal(matches(selected, source, start, end), true);
for (const changed of [{ ...source, page: 13 }, { ...source, text: text + "changed" }, { ...source, source_sha256: "b".repeat(64) }]) {
  assert.equal(matches(selected, changed, start, end), false);
}
assert.equal(matches({ ...selected, note: "changed" }, source, start, end), false);
assert.throws(() => preview(source, text.indexOf("😀") + 1, text.indexOf("😀") + 2));
assert.throws(() => preview({ ...source, text: "unsafe\u0000text" }, 0, 11));
assert.throws(() => preview({ ...source, page: 0 }, start, end));
assert.throws(() => preview({ ...source, source_sha256: "bad" }, start, end));
assert.throws(() => preview({ ...source, text: "x".repeat(8001) }, 0, 8001));
console.log("Markdown source excerpt checks passed");
