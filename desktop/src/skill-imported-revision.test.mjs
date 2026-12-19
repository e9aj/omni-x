import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { createHash, webcrypto } from "node:crypto";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
function load(name, dependencies = {}) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", compiled)(module, module.exports, (key) => {
    if (!(key in dependencies)) throw new Error("Unexpected test dependency");
    return dependencies[key];
  });
  return module.exports;
}
const fileReview = load("./skill-file-review.ts");
const portable = load("./portable-skill.ts", { "./skill-file-review": fileReview });
const { prepareImportedSkillRevision: prepare, confirmImportedSkillRevision: confirm } =
  load("./skill-imported-revision.ts", { "./skill-file-review": fileReview, "./portable-skill": portable });
const hash = (value) => createHash("sha256").update(value).digest("hex");
const original = "---\nname: notes-review\ndescription: Review notes\n---\n\nRead the note.\n";
function snapshot(content = original) {
  const file = { mode: 0o666, path: "SKILL.md", sha256: hash(content), size: Buffer.byteLength(content), type: "file" };
  const manifest = { files: [file], version: 1 };
  return { name: "notes-review", content, sha256: hash(JSON.stringify(manifest)), manifest, external_skill_references: [] };
}
const imported = fileReview.reviewLocalSkillFile(original.replace("Read the note.", "Review the selected note."));
const review = await prepare(snapshot(), imported);
assert.equal(review.source.instructions, "Read the note.");
assert.equal(review.imported.instructions, "Review the selected note.");
assert.equal((await confirm(review, snapshot(), imported)).source.sha256, review.source.sha256);
await assert.rejects(confirm(review, snapshot(original.replace("Read", "Edit")), imported));
await assert.rejects(confirm(review, snapshot(), fileReview.reviewLocalSkillFile(original)));
await assert.rejects(prepare(snapshot(original + "permissions: write\n"), imported));
await assert.rejects(prepare({ ...snapshot(), sha256: "0".repeat(64) }, imported));
await assert.rejects(prepare(snapshot(), fileReview.reviewLocalSkillFile(original.replace("notes-review", "other-skill"))));
console.log("Imported skill revision source and candidate verification passed");
