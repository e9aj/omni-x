import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, path => {
    if (!(path in dependencies)) throw new Error(`Unexpected dependency ${path}`);
    return dependencies[path];
  });
  return module.exports;
}
const digest = async text => createHash("sha256").update(text).digest("hex");
const windows = load("migration-message-window");
const multi = load("migration-multi-window", { "./migration-message-window": windows });
const recovery = load("migration-multi-window-recovery", {
  "./migration-batch": { noteDigest: digest }, "./migration-multi-window": multi, "./migration-message-window": windows,
});
const sha = "a".repeat(64);
function page(offset) {
  return { conversation_id: "fixture@1", source_sha256: sha, offset, total: 8, next_offset: offset ? null : 4,
    messages: Array.from({ length: 4 }, (_, i) => ({ role: "user", text: `Visible ${offset + i} PRIVATE`, truncated: false })) };
}
function storage() {
  const data = new Map();
  return { data, getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: k => data.delete(k) };
}
async function fixture() {
  const draft = multi.previewMultiWindowDraft([0, 4].map(offset => ({ window: page(offset), passages: [{ index: 0, start: 0, end: 9 }] })));
  const note = { path: "imports/combined.md", conversation_id: "fixture@1", source_sha256: sha, content_sha256: await digest(draft.note) };
  return { draft, note };
}
test("recovery stores numeric selections only and reconstructs both verified sides", async () => {
  const { draft, note } = await fixture();
  const store = storage();
  recovery.recordMultiWindowRecovery(store, note, draft, []);
  const raw = [...store.data.values()][0];
  assert.ok(!raw.includes("Visible") && !raw.includes("fixture") && !raw.includes("PRIVATE"));
  const record = recovery.findMultiWindowRecovery(store, note);
  const existing = "Different saved note";
  const existingHash = await digest(existing);
  const readList = async (_, offset) => ({ source_sha256: sha, offset, conversations: [{ id: "fixture@1" }] });
  const readPage = async (_, id, source, offset) => page(offset);
  const readNote = async path => ({ path, content: existing });
  const comparison = await recovery.compareMultiWindowRecovery(record, existingHash, "export.json", sha, readList, readPage, readNote, () => true);
  assert.equal(comparison.expected, draft.note);
  assert.equal(comparison.existing, existing);
  await assert.rejects(recovery.compareMultiWindowRecovery(record, existingHash, "export.json", "b".repeat(64), readList, readPage, readNote, () => true));
  await assert.rejects(recovery.compareMultiWindowRecovery(record, existingHash, "export.json", sha, readList,
    async (...args) => { const p = page(args[3]); p.messages[0].text = "Changed"; return p; }, readNote, () => true));
  await assert.rejects(recovery.compareMultiWindowRecovery(record, existingHash, "export.json", sha, readList, readPage,
    async path => ({ path, content: "Changed" }), () => true));
  let current = true;
  await assert.rejects(recovery.compareMultiWindowRecovery(record, existingHash, "export.json", sha, readList,
    async (...args) => { current = false; return readPage(...args); }, readNote, () => current));
  recovery.forgetMultiWindowRecovery(store, note);
  assert.equal(store.data.size, 0);
});
test("corrupt or excessive metadata never unlocks a note", async () => {
  const { draft, note } = await fixture();
  const store = storage();
  recovery.recordMultiWindowRecovery(store, note, draft, []);
  const key = [...store.data.keys()][0];
  const data = JSON.parse(store.getItem(key));
  data.records[0].pages[1].offset = 0;
  store.setItem(key, JSON.stringify(data));
  assert.throws(() => recovery.findMultiWindowRecovery(store, note));
  recovery.discardUnreadableMultiWindowRecovery(store);
  assert.equal(store.data.size, 0);
});
