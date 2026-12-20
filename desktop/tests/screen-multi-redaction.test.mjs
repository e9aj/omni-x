import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

async function moduleUrl(path, replacements = []) {
  const source = await readFile(new URL(path, import.meta.url), "utf8");
  let script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  for (const [from, to] of replacements) script = script.replace(from, to);
  return `data:text/javascript;base64,${Buffer.from(script).toString("base64")}`;
}
const excerpt = await moduleUrl("../src/screen-text-excerpt.ts");
const url = await moduleUrl("../src/screen-multi-redaction.ts", [["./screen-text-excerpt", excerpt]]);
const { previewScreenMultiRedaction: preview, screenMultiRedactionMatches: matches } = await import(url);

test("redacts distinct ranges in source order and preserves other line endings", () => {
  const source = "First\r\nsecret 😀\rnext";
  const ranges = [{ start: 13, end: 15 }, { start: 6, end: 12 }];
  const result = preview(source, ranges);
  assert.equal(result.text, "First\r\n[REDACTED] [REDACTED]\rnext");
  assert.equal(matches(result, source, ranges), true);
  assert.equal(matches(result, source + "!", ranges), false);
  assert.equal(matches({ ...result, text: "changed" }, source, ranges), false);
});

test("rejects overlap, split Unicode, whitespace, invalid and oversized selections", () => {
  for (const ranges of [[], [{ start: 0, end: 1 }], [{ start: 1, end: 2 }],
    [{ start: 0, end: 2 }, { start: 0, end: 2 }], [{ start: -1, end: 2 }],
    [{ start: 2, end: 3 }], [{ start: 0, end: 2, extra: true }]]) {
    assert.throws(() => preview("😀 x", ranges));
  }
  assert.throws(() => preview("x".repeat(20_001), [{ start: 0, end: 1 }]));
  assert.throws(() => preview("x".repeat(8001), [{ start: 0, end: 8001 }]));
});
