import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../src/workforce-knowledge.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", js)(module, module.exports);
const { validWorkforceNotePath, fingerprintWorkforceNote, addWorkforceNote } = module.exports;

test("reviews exact bounded local note content without accepting path escapes", async () => {
  for (const path of ["../x.md", "/x.md", "C:/x.md", ".history/x.md", "a\\b.md", "a//b.md"]) {
    assert.equal(validWorkforceNotePath(path), false);
  }
  const result = await fingerprintWorkforceNote("notes/test.md", { path: "notes/test.md", content: "A😀" });
  assert.equal(result.reference.bytes, 5);
  assert.match(result.reference.sha256, /^[a-f0-9]{64}$/);
  await assert.rejects(() => fingerprintWorkforceNote("a.md", { path: "b.md", content: "text" }));
  await assert.rejects(() => fingerprintWorkforceNote("a.md", { path: "a.md", content: "x".repeat(4001) }));
  const notes = addWorkforceNote([], result.reference);
  assert.throws(() => addWorkforceNote(notes, result.reference));
  assert.throws(() => addWorkforceNote([{ ...result.reference, bytes: 4000 },
    { ...result.reference, path: "b.md", bytes: 4000 }], { ...result.reference, path: "c.md", bytes: 1 }));
});
