import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, id => {
    if (!(id in dependencies)) throw new Error(`Unexpected import ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const register = load("meeting-action-register");
const { parseMeetingActionFile: parse } = load("meeting-action-file", { "./meeting-action-register": register });
const transcript = "Action: Review draft | Owner: Team A | Due: 2028-02-29\nAction: Update notes";
const entries = register.extractMeetingActionRegister(transcript).items;
const selected = [{ ...entries[0], action: "Review revised draft", reviewed: true }, { ...entries[1], reviewed: true }];
const exported = register.buildMeetingActionExport(selected, transcript, transcript);
const reopened = parse(exported, transcript);
assert.equal(reopened[0].action, "Review revised draft");
assert.equal(reopened[0].source, entries[0].source);
assert.equal(reopened[0].reviewed, false);
assert.equal(reopened[1].reviewed, false);
assert.deepEqual(parse(exported.replace(/\n/g, "\r\n"), transcript), reopened);
const modified = change => {
  const json = JSON.parse(exported);
  change(json);
  return JSON.stringify(json, null, 2) + "\n";
};
for (const bad of [
  modified(x => { x.format = "other"; }),
  modified(x => { x.actions[1].source_line = 1; }),
  modified(x => { x.actions[0].source_line = 100; }),
  modified(x => { x.actions[0].due = "2027-02-29"; }),
  modified(x => { x.actions[0].action = "hidden\u202evalue"; }),
  modified(x => { x.actions[0].extra = true; }),
  exported.replace('"format":', '"format": "other",\n  "format":'),
  "x".repeat(32769),
]) assert.throws(() => parse(bad, transcript));
assert.throws(() => parse(exported, "No actions here"));
assert.throws(() => parse(exported, Array.from({ length: 13 }, (_, i) => `Action: ${i}`).join("\n")));
console.log("Meeting action file round-trip and rejection checks passed");
