import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";

const require = createRequire(import.meta.url), cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const source = readFileSync(new URL(`../src/${name}.ts`, import.meta.url), "utf8");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports,
    path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports); return module.exports;
}
const { parseMessagePageSearch, validVisibleConversationQuery } = load("migration-window-search");
const sha = "a".repeat(64), id = "fixture@0";
const page = { source_sha256: sha, conversation_id: id, offset: 0, total: 2, pages: [0, 112], next_offset: null };

test("accepts only bounded ordered metadata for the exact source and conversation", () => {
  assert.deepEqual(parseMessagePageSearch(page, id, sha, 0), page);
  for (const bad of [{ ...page, pages: [4, 4] }, { ...page, pages: [3, 112] },
    { ...page, pages: [112, 0] }, { ...page, snippet: "unexpected" },
    { ...page, source_sha256: "b".repeat(64) }, { ...page, conversation_id: "other@0" },
    { ...page, next_offset: 50 }, { ...page, total: 25002 }]) {
    assert.throws(() => parseMessagePageSearch(bad, id, sha, 0));
  }
  assert.equal(validVisibleConversationQuery("ab"), false);
  assert.equal(validVisibleConversationQuery("bad\nquery"), false);
  assert.equal(validVisibleConversationQuery("needle"), true);
});
