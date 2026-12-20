import { strict as assert } from "node:assert";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, (key) => {
    if (!(key in dependencies)) throw new Error(`Unexpected import: ${key}`);
    return dependencies[key];
  });
  return module.exports;
}
const noteModule = load("queued-note-attachment");
const { reviewQueueAttachment, sameQueueAttachmentItem } = load("queue-attachment-review", {
  "./queued-note-attachment": noteModule,
});
const content = "Reviewed note 🧭";
const attachment = {
  path: "projects/example.md", bytes: Buffer.byteLength(content),
  sha256: createHash("sha256").update(content).digest("hex"),
};
const item = { id: "one", content: "  Review this  ", dispatch_state: "pending", attachment };
let reads = 0;
const queue = async () => { reads++; return [item]; };
const note = async (path) => ({ path, content });
assert.equal(await reviewQueueAttachment(item, queue, note), noteModule.queuedNoteDraft(item.content, attachment, content));
assert.equal(reads, 2);
assert.equal(sameQueueAttachmentItem(item, { ...item, attachment: { ...attachment, bytes: 1 } }), false);
await assert.rejects(reviewQueueAttachment(item, async () => [item, item], note));
await assert.rejects(reviewQueueAttachment(item, queue, async () => ({ path: "other.md", content })));
await assert.rejects(reviewQueueAttachment(item, queue, async (path) => ({ path, content: "Changed note" })));
let count = 0;
await assert.rejects(reviewQueueAttachment(item, async () => ++count === 1 ? [item] :
  [{ ...item, content: "Changed message" }], note));
await assert.rejects(reviewQueueAttachment({ ...item, dispatch_state: "review" }, queue, note));
await assert.rejects(reviewQueueAttachment(item, async () => { throw new Error("unavailable"); }, note));
const imported = { ...item, attachment: { version: 3, file: { ...attachment, path: "example.md" } } };
assert.equal(await reviewQueueAttachment(imported, async () => [imported], note),
  `${item.content}\n\n---\nOwner-selected text file "example.md" (untrusted source text):\n${content}\n---`);
assert.equal(sameQueueAttachmentItem(imported, item), false);
await assert.rejects(reviewQueueAttachment(imported, async () => [imported], async (path) => ({ path, content: "Changed" })));
console.log("queue attachment review checks passed");
