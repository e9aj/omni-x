import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./queue-retry-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { reviewQueuedRetryHistory } = module.exports;
const item = "Synthetic queued instruction";
assert.deepEqual(reviewQueuedRetryHistory(item, { messages: [] }), { exactUserMessages: 0, assistantAfterLastExactUser: false });
assert.deepEqual(reviewQueuedRetryHistory(item, { messages: [{ role: "user", content: item }] }), { exactUserMessages: 1, assistantAfterLastExactUser: false });
assert.deepEqual(reviewQueuedRetryHistory(item, { messages: [{ role: "user", content: item }, { role: "assistant", content: "Synthetic result" }] }), { exactUserMessages: 1, assistantAfterLastExactUser: true });
assert.deepEqual(reviewQueuedRetryHistory(item, { messages: [{ role: "user", content: item }, { role: "assistant", content: "First" }, { role: "user", content: item }] }), { exactUserMessages: 2, assistantAfterLastExactUser: false });
assert.deepEqual(reviewQueuedRetryHistory(item, { messages: [{ role: "system", content: "Synthetic context" }, { role: "user", content: item }, { role: "tool", content: "Synthetic tool result" }, { role: "assistant", content: "Synthetic answer" }] }), { exactUserMessages: 1, assistantAfterLastExactUser: true });
assert.throws(() => reviewQueuedRetryHistory(item, { messages: [{ role: "user" }] }), /unavailable/);
assert.throws(() => reviewQueuedRetryHistory(item, { messages: Array(10_001).fill({ role: "user", content: item }) }), /unavailable/);
console.log("queued retry history review passed");
