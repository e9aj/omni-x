import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`../src/${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, key => {
    if (!(key in dependencies)) throw Error("Unexpected dependency");
    return dependencies[key];
  });
  return module.exports;
}
const register = load("meeting-action-register");
const plan = load("meeting-follow-up-plan", { "./meeting-action-register": register });
const { buildMeetingFollowUpFile: build, readMeetingFollowUpFile: read } = load("meeting-follow-up-file", {
  "./meeting-action-register": register, "./meeting-follow-up-plan": plan,
});
const source = "Private transcript line\nAction: Review draft | Owner: Alex | Due: 2026-12-20\nAction: Prepare notes";
const items = register.extractMeetingActionRegister(source).items.map(item => ({ ...item, reviewed: true }));
const statuses = [{ line: 2, state: "blocked" }, { line: 3, state: "open" }];
const date = "2026-12-20";

test("follow-up choices round trip without including the transcript", () => {
  const text = build(items, source, source, statuses, date);
  assert.doesNotMatch(text, /Private transcript line/);
  const recovered = read(text, items, source, source);
  assert.deepEqual(recovered.statuses, statuses);
  assert.equal(recovered.asOf, date);
  assert.match(recovered.plan, /Status: blocked/);
  assert.match(recovered.plan, /No tasks have been created or sent/);
});

test("changed actions, stale transcript, malformed and forged choices fail closed", () => {
  const text = build(items, source, source, statuses, date);
  assert.throws(() => read(text, [{ ...items[0], action: "Different" }, items[1]], source, source));
  assert.throws(() => read(text, items, source, source + " changed"));
  assert.throws(() => read(text.replace('"blocked"', '"done", "extra": true'), items, source, source));
  assert.throws(() => read(text.replace('"blocked"', '"invented"'), items, source, source));
  assert.throws(() => read(text.replace('"line": 2', '"line": 3'), items, source, source));
  assert.throws(() => read(text.replace(date, "2026-02-30"), items, source, source));
  assert.throws(() => read("x".repeat(32769), items, source, source));
});
