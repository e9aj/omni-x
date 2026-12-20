import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", output)(module, module.exports, key => {
    if (!(key in dependencies)) throw new Error(`Unexpected dependency ${key}`);
    return dependencies[key];
  });
  return module.exports;
}
const attachment = load("queued-note-attachment");
const { reviewProtectedQueuePrefix: review, matchesReviewedQueueHead: matches, sameReviewedQueueBatch: same } =
  load("queue-reviewed-batch", { "./queued-note-attachment": attachment });
const content = "Local synthetic text";
const file = { path: "fixture.txt", bytes: Buffer.byteLength(content), sha256: createHash("sha256").update(content).digest("hex") };
const plain = id => ({ id, content: `Message ${id}`, dispatch_state: "pending", attachment: null });
const protectedItem = { ...plain("2"), attachment: { version: 3, file } };
const read = async (_item, path) => ({ path, content });

const queue = [plain("1"), protectedItem, plain("3")];
const entries = await review(queue, read);
assert.equal(entries.length, 3);
assert.match(entries[1].draft, /Owner-selected text file "fixture.txt"/);
assert.equal(matches(protectedItem, entries[1]), true);
assert.equal(matches({ ...protectedItem, content: "Changed" }, entries[1]), false);
assert.equal(matches({ ...protectedItem, dispatch_state: "review" }, entries[1]), false);
assert.equal(matches({ ...protectedItem, attachment: { version: 3, file: { ...file, sha256: "0".repeat(64) } } }, entries[1]), false);
assert.equal(same(entries, await review(queue, read)), true);
assert.equal(same(entries, [...entries].reverse()), false);
await assert.rejects(() => review(queue, async (_item, path) => ({ path, content: "Changed" })));
assert.equal((await review([plain("1"), { ...plain("2"), attachment: file }, plain("3")], read)).length, 1);
assert.equal((await review(Array.from({ length: 8 }, (_, i) => plain(String(i))), read)).length, 5);
await assert.rejects(() => review([plain("1"), plain("1")], read));
console.log("Reviewed protected FIFO batch checks passed");
