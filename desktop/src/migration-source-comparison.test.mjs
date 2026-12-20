import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./migration-source-comparison.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { validMigrationExportPath: validPath, checkedMigrationSourcePage: page, compareMigrationSources: compare } = module.exports;
const a = "a".repeat(64), b = "b".repeat(64);
const first = { path: "exports/first.json", source: { conversation_id: "first@0", source_sha256: a, content: "First visible note" } };
const second = { path: "exports/second.zip", id: "second@201", source: b };
test("validates workspace-relative paths and pinned selectable pages", () => {
  assert.ok(validPath("exports\\first.json"));
  for (const path of ["../first.json", "C:\\first.json", "/first.json", "file.txt", "a/../b.zip"]) assert.equal(validPath(path), false);
  const raw = { source_sha256: b, offset: 200, next_offset: null, conversations: [{ id: "second@201", title: "Example" }] };
  assert.deepEqual(page(raw, 200, b).items, [{ id: "second@201", title: "Example" }]);
  assert.throws(() => page(raw, 0, b));
  assert.throws(() => page(raw, 200, a));
  assert.throws(() => page({ ...raw, conversations: [...raw.conversations, ...raw.conversations] }, 200));
});
test("rechecks both explicitly selected exports and rejects drift or stale requests", async () => {
  const calls = [];
  const inspect = async (path, id, sha) => {
    calls.push(path);
    return { conversation_id: id, source_sha256: sha, content: path === first.path ? first.source.content : "Second visible note" };
  };
  assert.deepEqual(await compare(first, second, inspect, () => true), { first: "First visible note", second: "Second visible note" });
  assert.deepEqual(calls, [first.path, second.path]);
  calls.length = 0;
  await assert.rejects(compare({ ...first, source: { ...first.source, content: "old" } }, second, inspect, () => true));
  assert.deepEqual(calls, [first.path]);
  await assert.rejects(compare(first, second, inspect, () => false));
  await assert.rejects(compare(first, second, async (path, id, sha) => ({ conversation_id: id, source_sha256: path === second.path ? a : sha, content: first.source.content }), () => true));
});
