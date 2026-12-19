import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-destination-preflight.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireMissingMigrationDestinations: check } = module.exports;
const seen = [];
await check(["imports/one.md", "imports/two.md"], async (path) => { seen.push(path); throw new Error("Brain note not found"); });
assert.deepEqual(seen, ["imports/one.md", "imports/two.md"]);
await assert.rejects(check(["imports/existing.md"], async () => ({ content: "existing" })), /already exists/);
await assert.rejects(check(["imports/unknown.md"], async () => { throw new Error("offline"); }), /could not be checked/);
await assert.rejects(check(["imports/one.md"], async () => null), /already exists/);
await assert.rejects(check(["imports/Café.md", "IMPORTS/Cafe\u0301.md"], async () => { throw new Error("Brain note not found"); }), /unique/);
await assert.rejects(check([], async () => undefined), /unique/);
for (const path of ["../outside.md", "/absolute.md", "folder//bad.md", "wrong.txt", "folder\\file.md"]) {
  let called = false;
  await assert.rejects(check([path], async () => { called = true; }), /valid/);
  assert.equal(called, false);
}
console.log("migration destination preflight checks passed");
