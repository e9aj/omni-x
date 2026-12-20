import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
function load(name, deps = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, key => {
    if (!(key in deps)) throw new Error("Unexpected dependency"); return deps[key];
  });
  return module.exports;
}
const destinations = load("migration-destination-preflight");
const { markdownLinkCandidates: scan, markdownLinkReviewDraft: draft } = load("markdown-link-review", {
  "./migration-destination-preflight": destinations,
});
const page = { source_sha256: "a".repeat(64), offset: 0, next_offset: null,
  preview: "[one](../guide.md#intro)![image](assets/chart.png)\n[anchor](#section) [external](https://example.test) [encoded](a%20b.md) [absolute](/root.md) [ref][id] [[wiki]]" };
const result = scan(page);
assert.deepEqual(result.candidates.map(item => [item.kind, item.target]), [
  ["link", "../guide.md#intro"], ["image", "assets/chart.png"], ["link", "#section"],
]);
const output = draft(page, "imports/note.md", [{ index: 0, state: "update" }, { index: 2, state: "unresolved" }]);
assert.match(output, /Source page: 1/);
assert.match(output, /unresolved/);
assert.doesNotMatch(output, /example\.test|chart\.png|\[\[wiki\]\]/);
assert.throws(() => draft(page, "../escape.md", [{ index: 0, state: "keep" }]));
assert.throws(() => draft(page, "imports/note.md", [{ index: 0, state: "invented" }]));
assert.throws(() => draft(page, "imports/note.md", [{ index: 0, state: "keep" }, { index: 0, state: "update" }]));
assert.throws(() => scan({ ...page, source_sha256: "invalid" }));
const boundary = scan({ ...page, offset: 8000, next_offset: 16000, preview: "[first](a.md)\n[middle](b.md)\n[last](c.md)" });
assert.deepEqual(boundary.candidates.map(item => item.target), ["b.md"]);
const bounded = scan({ ...page, preview: Array.from({ length: 43 }, (_, i) => `[x](file${i}.md)`).join("\n") });
assert.equal(bounded.candidates.length, 40); assert.equal(bounded.omitted, 3);
console.log("Markdown link review checks passed");
