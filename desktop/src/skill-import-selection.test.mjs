import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", output)(module, module.exports, (id) => {
    if (!(id in dependencies)) throw new Error(`Unexpected import ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const comparison = load("./skill-revision-comparison.ts");
const { skillImportParts, selectedSkillRevision: select, suggestSkillRevisionName: suggest } =
  load("./skill-import-selection.ts", { "./skill-revision-comparison": comparison });
const review = { source: { name: "review-notes", description: "Saved description", instructions: "First old\nAnchor\nLast old" },
  imported: { name: "review-notes", description: "Imported description", instructions: "First new\nAnchor\nLast new" } };
const parts = skillImportParts(review).filter((part) => part.kind === "change");
assert.equal(parts.length, 2);
assert.deepEqual(select(review, "review-notes-v3", ["review-notes-v2"], false, [0]), {
  name: "review-notes-v3", description: "Saved description", instructions: "First new\nAnchor\nLast old" });
assert.equal(select(review, "new-name", [], true, [1, 0]).instructions, review.imported.instructions);
assert.equal(select(review, "new-name", [], true, []).instructions, review.source.instructions);
assert.equal(suggest("review-notes", ["review-notes-v2", "review-notes-v3"]), "review-notes-v4");
assert.ok(suggest("a".repeat(64), []).length <= 64);
assert.throws(() => select(review, "review-notes", [], true, [0]));
assert.throws(() => select(review, "taken", ["taken"], true, [0]));
assert.throws(() => select(review, "Invalid Name", [], true, [0]));
assert.throws(() => select(review, "new-name", [], false, []));
assert.throws(() => select(review, "new-name", [], false, [0, 0]));
assert.throws(() => select(review, "new-name", [], false, [20]));
const large = { ...review, source: { ...review.source, instructions: Array(251).fill("old").join("\n") },
  imported: { ...review.imported, instructions: "replacement" } };
assert.equal(skillImportParts(large).length, 1);
assert.equal(select(large, "new-name", [], false, [0]).instructions, "replacement");
console.log("Selective skill revision checks passed");
