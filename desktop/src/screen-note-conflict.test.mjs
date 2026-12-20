import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (key) => {
    if (!(key in dependencies)) throw new Error(`Unexpected dependency ${key}`);
    return dependencies[key];
  });
  return module.exports;
}
const recovery = load("screen-note-recovery");
const { reviewScreenNoteConflict: review, requireCurrentScreenNoteConflict: requireCurrent } = load("screen-note-conflict", {
  "./screen-note-recovery": recovery,
});
const path = "Imports/fixture.md", attempted = "Attempted synthetic text", existing = "Different synthetic text";
const note = await recovery.fingerprintScreenNote(path, attempted);

test("different existing note is reviewed and must remain identical before lock release", async () => {
  const value = { path, content: existing };
  const checked = await review(note, value);
  assert.equal(checked.content, existing);
  await requireCurrent(note, checked, value);
  await assert.rejects(requireCurrent(note, checked, { path, content: "Changed" }), /changed/);
  await assert.rejects(requireCurrent(note, { ...checked, path: "other.md" }, value), /changed/);
});

test("matching, malformed, oversized or misdirected notes cannot release a conflict lock", async () => {
  await assert.rejects(review(note, { path, content: attempted }), /matches/);
  await assert.rejects(review(note, { path: "other.md", content: existing }), /could not/);
  await assert.rejects(review(note, { path, content: "é".repeat(50_001) }), /could not/);
  await assert.rejects(review({ ...note, note_bytes: -1 }, { path, content: existing }), /could not/);
  await assert.rejects(review(note, null), /could not/);
  assert.equal((await review(note, { path, content: "" })).content, "");
});
