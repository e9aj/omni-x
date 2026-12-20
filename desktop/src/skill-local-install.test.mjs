import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const modules = new Map();
function load(name) {
  if (modules.has(name)) return modules.get(name);
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, path => {
    if (!path.startsWith("./")) throw new Error("Unexpected dependency");
    return load(path.slice(2));
  });
  modules.set(name, module.exports); return module.exports;
}
const { reviewLocalSkillFile } = load("skill-file-review");
const { prepareLocalSkillInstall: prepare, reviewedLocalSkillInstall: request,
  requireDisabledSkillReadback: readback } = load("skill-local-install");
const raw = "---\r\nname: example-skill\r\ndescription: Local example\r\n---\r\n\r\nFirst line\r\nSecond line\r\n";
const source = reviewLocalSkillFile(raw);
const skill = { name: "example-skill", path: "local/SKILL.md", source: "omnix-custom", description: "Local example",
  permissions: [], credentials: [], dependencies: [], installed: true, enabled: false };
const inspected = { name: skill.name, content: "---\nname: example-skill\ndescription: Local example\n---\n\nFirst line\nSecond line\n",
  manifest: { version: 1, files: [{ path: "SKILL.md", type: "file" }] }, external_skill_references: [] };

test("previews the exact normalised disabled draft and requests only instruction fields", () => {
  const review = prepare(source, []);
  assert.equal(review.content, inspected.content);
  assert.deepEqual(request(review, source, []), { name: skill.name, description: skill.description, instructions: "First line\nSecond line" });
  assert.deepEqual(readback(review, inspected, { skills: [skill] }), skill);
});

test("rejects collisions, modified sources and authority declarations", () => {
  const review = prepare(source, []);
  assert.throws(() => prepare(source, [skill.name]));
  assert.throws(() => request(review, reviewLocalSkillFile(raw.replace("First", "Changed")), []));
  assert.throws(() => request(review, source, [skill.name]));
  assert.throws(() => prepare(reviewLocalSkillFile(raw + "\npermissions: network"), []));
  assert.throws(() => prepare(reviewLocalSkillFile(raw + "\n\u202ehidden"), []));
  assert.throws(() => prepare(reviewLocalSkillFile(raw + "\npassword=synthetic-value"), []));
  assert.throws(() => prepare(reviewLocalSkillFile(raw + "\nperson@example.org"), []));
});

test("readback never treats enabled, changed or expanded packages as disabled success", () => {
  const review = prepare(source, []);
  for (const changed of [{ ...skill, enabled: true }, { ...skill, installed: false },
    { ...skill, permissions: ["network"] }, { ...skill, credentials: ["token"] }]) {
    assert.throws(() => readback(review, inspected, { skills: [changed] }));
  }
  for (const changed of [{ ...inspected, content: inspected.content + "changed" },
    { ...inspected, manifest: { version: 1, files: [...inspected.manifest.files, { path: "run.py", type: "file" }] } },
    { ...inspected, external_skill_references: ["other"] }]) assert.throws(() => readback(review, changed, { skills: [skill] }));
});
