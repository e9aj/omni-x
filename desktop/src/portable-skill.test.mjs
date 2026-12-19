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
const review = load("./skill-file-review.ts");
const { portableSkillSnapshot, confirmPortableSkill } = load("./portable-skill.ts", { "./skill-file-review": review });
const hash = (value) => createHash("sha256").update(value).digest("hex");
const content = "---\nname: notes-review\ndescription: Review notes\n---\n\nRead the selected note.\n";
function snapshot(text = content) {
  const file = { mode: 0o666, path: "SKILL.md", sha256: hash(text), size: Buffer.byteLength(text), type: "file" };
  const manifest = { files: [file], version: 1 };
  return { name: "notes-review", content: text, sha256: hash(JSON.stringify(manifest)), manifest, external_skill_references: [] };
}
const source = snapshot();
const portable = await portableSkillSnapshot(source, "notes-review");
assert.equal(portable.content, content);
confirmPortableSkill(portable, await portableSkillSnapshot(snapshot(), "notes-review"));
const changed = await portableSkillSnapshot(snapshot(content + "Another step.\n"), "notes-review");
assert.throws(() => confirmPortableSkill(portable, changed), /changed/);
await assert.rejects(portableSkillSnapshot({ ...source, content: content.replace("Read", "Edit") }, "notes-review"));
await assert.rejects(portableSkillSnapshot({ ...source, sha256: "0".repeat(64) }, "notes-review"));
await assert.rejects(portableSkillSnapshot({ ...source, external_skill_references: ["other"] }, "notes-review"));
await assert.rejects(portableSkillSnapshot({ ...source, manifest: { ...source.manifest, files: [...source.manifest.files, { path: "run.py" }] } }, "notes-review"));
await assert.rejects(portableSkillSnapshot(snapshot(content + "permissions: write\n"), "notes-review"));
await assert.rejects(portableSkillSnapshot(source, "different-name"));
console.log("Portable skill review checks passed");
