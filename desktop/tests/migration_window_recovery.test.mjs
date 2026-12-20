import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";

const require = createRequire(import.meta.url), cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const source = readFileSync(new URL(`../src/${name}.ts`, import.meta.url), "utf8");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports,
    path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports); return module.exports;
}
const { previewWindowDraft } = load("migration-message-window");
const { noteDigest } = load("migration-batch");
const { WINDOW_RECOVERY_KEY, readWindowRecovery, recordWindowRecovery, forgetWindowRecovery,
  findWindowRecovery, discardUnreadableWindowRecovery, compareWindowRecovery } = load("migration-window-recovery");
const source = "a".repeat(64), id = "fixture@201";
const page = { conversation_id: id, source_sha256: source, offset: 112, total: 113, next_offset: null,
  messages: [{ role: "user", text: "Private source passage", truncated: false }] };
const draft = previewWindowDraft(page, [{ index: 0, start: 0, end: 7 }]);
function storage() {
  const values = new Map();
  return { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key) };
}

test("persists only bounded numeric selection metadata bound to the ordinary journal", async () => {
  const store = storage(), note = { path: "imports/note.md", source_sha256: source, content_sha256: await noteDigest(draft.note), conversation_id: id };
  recordWindowRecovery(store, note, draft, []);
  const raw = store.getItem(WINDOW_RECOVERY_KEY);
  assert.doesNotMatch(raw, /Private|fixture|conversation_id|source passage/);
  assert.equal(findWindowRecovery(store, { ...note, content_sha256: "b".repeat(64) }), undefined);
  assert.equal(findWindowRecovery(store, note).position, 201);
  assert.throws(() => discardUnreadableWindowRecovery(store));
  assert.equal(readWindowRecovery(store).length, 1);
  forgetWindowRecovery(store, note);
  assert.equal(store.getItem(WINDOW_RECOVERY_KEY), null);
  store.setItem(WINDOW_RECOVERY_KEY, "{bad");
  assert.throws(() => readWindowRecovery(store));
  discardUnreadableWindowRecovery(store);
  assert.equal(store.getItem(WINDOW_RECOVERY_KEY), null);
});

test("reconstructs exact later messages and verifies the current note before comparison", async () => {
  const record = { path: "imports/note.md", source_sha256: source, content_sha256: await noteDigest(draft.note),
    position: 201, offset: 112, passages: draft.passages };
  const existing = "Different existing note", existingHash = await noteDigest(existing);
  const calls = [];
  const list = async (path, offset) => { calls.push(["list", path, offset]); return { source_sha256: source, offset, conversations: [{ id }] }; };
  const window = async (...args) => { calls.push(["window", ...args]); return page; };
  const note = async path => { calls.push(["note", path]); return { path, content: existing }; };
  const result = await compareWindowRecovery(record, existingHash, "export.json", source, list, window, note, () => true);
  assert.equal(result.expected, draft.note);
  assert.equal(result.existing, existing);
  assert.deepEqual(calls, [["list", "export.json", 200], ["window", "export.json", id, source, 112], ["note", "imports/note.md"]]);
  await assert.rejects(compareWindowRecovery(record, existingHash, "export.json", "b".repeat(64),
    () => assert.fail("Unexpected read"), window, note, () => true));
  await assert.rejects(compareWindowRecovery(record, existingHash, "export.json", source, list,
    async () => ({ ...page, messages: [{ role: "user", text: "Changed source", truncated: false }] }), note, () => true));
  await assert.rejects(compareWindowRecovery(record, existingHash, "export.json", source, list, window,
    async () => ({ path: record.path, content: "Changed existing" }), () => true));
  await assert.rejects(compareWindowRecovery(record, existingHash, "export.json", source,
    () => assert.fail("Unexpected read"), window, note, () => false));
});
