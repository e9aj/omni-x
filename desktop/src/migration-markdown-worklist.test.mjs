import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, key => {
    if (!(key in dependencies)) throw new Error(key);
    return dependencies[key];
  });
  return module.exports;
}
const picker = load("migration-source-picker");
const { addMarkdownSource, recordMarkdownImport } = load("migration-markdown-worklist", {
  "./migration-source-picker": picker,
});
const receipt = { sourcePath: "exports/one.md", sourceSha256: "a".repeat(64),
  noteSha256: "b".repeat(64), destination: "brain/one.md", scope: "pages" };

test("worklist accepts bounded workspace Markdown paths and rejects duplicates and traversal", () => {
  const first = addMarkdownSource([], "exports/one.md");
  assert.equal(addMarkdownSource(first, "EXPORTS/ONE.MD"), first);
  assert.equal(addMarkdownSource(first, "../outside.md"), first);
  assert.equal(addMarkdownSource(first, "exports/other.json"), first);
  let items = first;
  for (let i = 0; i < 20; i++) items = addMarkdownSource(items, `exports/${i}.md`);
  assert.equal(items.length, 10);
});

test("only exact-source verified receipts mark an item and preserve selected-page scope", () => {
  const items = addMarkdownSource(addMarkdownSource([], receipt.sourcePath), "exports/two.md");
  assert.deepEqual(recordMarkdownImport(items, { ...receipt, sourceSha256: "invalid" }), items);
  const marked = recordMarkdownImport(items, receipt);
  assert.deepEqual(marked[0].verified, receipt);
  assert.equal(marked[1].verified, undefined);
  assert.equal(recordMarkdownImport(items, { ...receipt, sourcePath: "exports/other.md" })[0].verified, undefined);
  assert.equal(items[0].verified, undefined);
});
