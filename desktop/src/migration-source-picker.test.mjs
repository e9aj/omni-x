import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./migration-source-picker.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { validMigrationSourcePath: valid } = module.exports;

test("accepts only the requested relative workspace source type", () => {
  assert.equal(valid("exports/conversations.JSON", "conversation"), true);
  assert.equal(valid("exports/archive.zip", "conversation"), true);
  assert.equal(valid("notes/α.md", "markdown"), true);
  assert.equal(valid("notes/α.md", "conversation"), false);
  assert.equal(valid("exports/archive.zip", "markdown"), false);
  for (const path of ["", "/outside.json", "../outside.json", "a/../outside.json",
    "C:\\outside.json", "\\\\server\\file.json", "a//b.json", "a./b.json", "a\u0000.json",
    "a:stream.json", "hidden\u202e.json", "x".repeat(401) + ".json"]) assert.equal(valid(path, "conversation"), false, path);
});
