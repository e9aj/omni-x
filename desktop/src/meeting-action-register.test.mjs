import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./meeting-action-register.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { extractMeetingActionRegister: extract, validMeetingAction: valid, reviewedMeetingActions: reviewed,
  renderMeetingActionRegister: render, meetingActionTaskDraft: task } = module.exports;
const transcript = "Action: Send draft | Owner: Ada | Due: 2028-02-29\nActions:\n- Review budget\nOther section\n- Ignore";
const result = extract(transcript);
assert.equal(result.items.length, 2);
assert.deepEqual(result.items[0], { line: 1, source: "Action: Send draft | Owner: Ada | Due: 2028-02-29",
  action: "Send draft", owner: "Ada", due: "2028-02-29", reviewed: false });
assert.equal(result.items[1].owner, "");
assert.equal(valid({ ...result.items[0], due: "2027-02-29" }), false);
assert.throws(() => reviewed(result.items, transcript, transcript + " changed"), /changed/);
assert.throws(() => task(result.items[0]), /Review/);
const item = { ...result.items[0], action: "<script> *draft*", reviewed: true };
assert.equal(JSON.parse(task(item)).owner, "Ada");
assert.equal(render([item]).includes("<script>"), false);
assert.equal(render([item]).includes("&lt;script&gt;"), true);
assert.equal(extract(Array.from({ length: 15 }, () => "Action: Review").join("\n")).omitted, 3);
console.log("meeting action register checks passed");
