import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-visible-search.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseVisibleConversationSearch: parse, validVisibleConversationQuery: valid } = module.exports;
const hash = "a".repeat(64);
const result = { source_sha256: hash, total: 1, offset: 0, next_offset: null,
  matches: [{ id: "fixture@200", message_count: 1, import_truncated: false, page_offset: 200 }] };
assert.equal(valid("  abc  "), true);
assert.equal(valid("ab"), false);
assert.equal(valid("bad\nquery"), false);
assert.deepEqual(parse(result, hash, 0), result);
for (const invalid of [
  { ...result, source_sha256: "b".repeat(64) }, { ...result, next_offset: 50 },
  { ...result, total: 2 }, { ...result, snippet: "private" },
  { ...result, matches: [{ ...result.matches[0], page_offset: 0 }] },
  { ...result, matches: [{ ...result.matches[0], snippet: "private" }] },
  { ...result, matches: [{ ...result.matches[0], id: "fixture@10000" }] },
]) assert.throws(() => parse(invalid, hash, 0));
console.log("Visible conversation search checks passed");
