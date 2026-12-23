import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./goal-recovery-task-filter.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { filterRecoveryTasks } = module.exports;
const tasks = [
  { id: "abc", parent_id: null, state: "failed" },
  { id: "def", parent_id: "abc", state: "completed" },
  { id: "ghi", parent_id: null, state: "cancelled" },
];
assert.deepEqual(filterRecoveryTasks(tasks, "all", "", false), tasks);
assert.deepEqual(filterRecoveryTasks(tasks, "all", " ABC ", false), tasks.slice(0, 2));
assert.deepEqual(filterRecoveryTasks(tasks, "completed", "abc", true), []);
assert.deepEqual(filterRecoveryTasks(tasks, "failed", "", true), [tasks[0]]);
assert.deepEqual(filterRecoveryTasks(tasks, "all", "missing", false), []);
assert.equal(filterRecoveryTasks(tasks, "completed", "", false)[0], tasks[1]);
console.log("Goal recovery task filtering checks passed");
