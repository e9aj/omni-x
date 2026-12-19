import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, path => {
    if (!(path in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[path];
  });
  return module.exports;
}
const register = load("meeting-action-register");
const { parseMeetingActionRestore: parse, previewMeetingActionRestore: preview,
  restoreReviewedMeetingActions: restore } = load("meeting-action-restore", { "./meeting-action-register": register });
const transcript = "Action: Review draft | Owner: Team A | Due: 2028-02-29\nAction: Check & <notes>";
const items = register.extractMeetingActionRegister(transcript).items.map(item => ({ ...item, reviewed: true }));
items[0].action = "Review [draft] & <notes>";
const raw = register.renderMeetingActionRegister(items);
const wrapped = "# Meeting action register\n\nThis is a user-edited local artefact. Review its contents before reuse.\n\n" + raw + "\n";
for (const content of [raw, wrapped]) {
  const restored = parse(content, transcript);
  assert.equal(restored[0].action, items[0].action);
  assert.equal(restored[0].owner, "Team A");
  assert.equal(restored[0].due, "2028-02-29");
  assert.equal(restored[1].owner, "");
  assert.ok(restored.every(item => !item.reviewed));
}
assert.equal(parse(raw, transcript.replace("Review draft", "Review another"))[0].source,
  "Action: Review another | Owner: Team A | Due: 2028-02-29");
assert.throws(() => parse(raw, "Unrelated transcript"));
assert.throws(() => parse(raw + "\nmodified", transcript));
assert.throws(() => parse(wrapped.slice(0, -1), transcript));
assert.throws(() => parse(register.renderMeetingActionRegister([{ ...items[0], action: "A · Owner: B" }]), transcript));
const path = "meetings/actions.md";
const read = async () => ({ path, content: wrapped });
const checked = await preview(path, transcript, read);
assert.equal((await restore(checked, path, transcript, read)).length, 2);
await assert.rejects(restore(checked, path, transcript + "\\n", read), /changed/);
await assert.rejects(restore(checked, path, transcript, async () => ({ path, content: raw })), /changed/);
await assert.rejects(preview("../outside.md", transcript, read), /valid relative/);
await assert.rejects(preview(path, transcript, async () => ({ path: "other.md", content: raw })), /verified/);
await assert.rejects(preview(path, transcript, read, () => false), /changed/);
console.log("Meeting action restore checks passed");
