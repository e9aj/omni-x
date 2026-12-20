import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
function load(name, deps = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (key) => {
    if (!(key in deps)) throw new Error("Unexpected dependency"); return deps[key];
  });
  return module.exports;
}
const register = load("meeting-action-register");
const { followUpBucket: bucket, validFollowUpDate: valid, prepareMeetingFollowUpPlan: plan, previewFollowUpCarry: carry, summariseFollowUpTriage: summary } =
  load("meeting-follow-up-plan", { "./meeting-action-register": register });
assert.equal(valid("2024-02-29"), true);
assert.equal(valid("2025-02-29"), false);
assert.equal(bucket("2026-12-19", "open", "2026-12-20"), "date_passed");
assert.equal(bucket("2026-12-20", "blocked", "2026-12-20"), "today");
assert.equal(bucket("2026-12-21", "unknown", "2026-12-20"), "upcoming");
assert.equal(bucket("", "unknown", "2026-12-20"), "unscheduled");
assert.equal(bucket("2026-12-19", "done", "2026-12-20"), "done");
assert.throws(() => bucket("2026-02-30", "open", "2026-12-20"));
assert.throws(() => bucket("", "invented", "2026-12-20"));
const source = "Action: Review draft | Owner: Alex | Due: 2026-12-19\nAction: Send notes\nAction: Private line";
const items = register.extractMeetingActionRegister(source).items.map((item, index) => ({ ...item, reviewed: index < 2 }));
const statuses = [{ line: 1, state: "blocked" }, { line: 2, state: "unknown" }];
assert.deepEqual(summary(items, statuses, "2026-12-20"), {
  counts: { date_passed: 1, today: 0, upcoming: 0, unscheduled: 1, done: 0 }, untriaged: 0,
});
assert.equal(summary(items, [statuses[0]], "2026-12-20").untriaged, 1);
assert.throws(() => summary(items, [statuses[0], statuses[0]], "2026-12-20"));
assert.throws(() => summary(items, [{ line: 3, state: "done" }], "2026-12-20"));
assert.throws(() => summary(items, statuses, "2026-02-30"));
const output = plan(items, source, source, statuses, "2026-12-20");
assert.match(output, /Due date passed/);
assert.match(output, /No due date/);
assert.match(output, /Status: blocked/);
assert.doesNotMatch(output, /Private line/);
assert.match(output, /No tasks have been created or sent/);
assert.throws(() => plan(items, source, source + " changed", statuses, "2026-12-20"));
assert.throws(() => plan(items, source, source, [statuses[0]], "2026-12-20"));
assert.throws(() => plan(items, source, source, [statuses[0], statuses[0]], "2026-12-20"));
assert.throws(() => plan(items, source, source, statuses, "2026-02-30"));
assert.throws(() => plan([{ ...items[0], source: "altered" }, ...items.slice(1)], source, source, statuses, "2026-12-20"));
const hostile = [{ ...items[0], action: "<script>bad</script> [link](x)" }, ...items.slice(1)];
assert.doesNotMatch(plan(hostile, source, source, statuses, "2026-12-20"), /<script>|\[link\]\(x\)/);
// A shifted, unchanged source line can be proposed for explicit review. Changed details cannot.
const revised = "Heading\nAction: Review draft | Owner: Alex | Due: 2026-12-19\nAction: Send notes";
const revisedItems = register.previewMeetingActionReconciliation(items, source, revised).items;
const previous = { items, source, statuses };
assert.deepEqual(carry(previous, revisedItems, revised, revised), { candidates: [
  { line: 2, previousLine: 1, state: "blocked", action: "Review draft", owner: "Alex", due: "2026-12-19" },
  { line: 3, previousLine: 2, state: "unknown", action: "Send notes", owner: "", due: "" },
], reset: 0 });
const edited = revisedItems.map((item, index) => index ? item : { ...item, owner: "Sam" });
assert.deepEqual(carry(previous, edited, revised, revised).candidates.map(item => item.line), [3]);
assert.equal(carry(previous, edited, revised, revised).reset, 1);
const changed = "Action: Review final draft | Owner: Alex | Due: 2026-12-19\nAction: Send notes";
const changedItems = register.previewMeetingActionReconciliation(items, source, changed).items.map(item => ({ ...item, reviewed: true }));
assert.deepEqual(carry(previous, changedItems, changed, changed).candidates.map(item => item.line), [2]);
const repeated = "Action: Send notes\nAction: Send notes";
const repeatedItems = register.extractMeetingActionRegister(repeated).items.map(item => ({ ...item, reviewed: true }));
assert.equal(carry(previous, repeatedItems, repeated, repeated).candidates.length, 0);
assert.throws(() => carry(previous, revisedItems, revised, revised + " changed"));
assert.throws(() => carry({ ...previous, statuses: [statuses[0], statuses[0]] }, revisedItems, revised, revised));
assert.throws(() => carry({ ...previous, statuses: [{ line: 1, state: "invented" }] }, revisedItems, revised, revised));
assert.deepEqual(previous.statuses, statuses);
console.log("Meeting follow-up plan checks passed");
