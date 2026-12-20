import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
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
const batch = load("migration-batch");
const long = load("migration-long-message");
const recovery = load("migration-fragment-recovery", { "./migration-batch": batch, "./migration-long-message": long });
const sha = "a".repeat(64);
const fragment = { conversation_id: "fixture@201", source_sha256: sha, index: 3, offset: 24000,
  total: 24012, next_offset: null, role: "assistant", text: "Visible 😀 hi" };
function store() {
  const values = new Map();
  return { values, getItem: k => values.get(k) ?? null, setItem: (k, v) => values.set(k, v), removeItem: k => values.delete(k) };
}
async function fixture() {
  const draft = long.previewLongMessageDraft(fragment, 0, 7);
  const binding = { path: "Imports/selected.md", conversation_id: fragment.conversation_id,
    source_sha256: sha, content_sha256: await batch.noteDigest(draft.note) };
  const existing = "Different existing note";
  return { draft, binding, existing, existingSha: await batch.noteDigest(existing) };
}
test("stores only bounded numeric positions and reconstructs against the exact source", async () => {
  const { draft, binding, existing, existingSha } = await fixture();
  const storage = store();
  recovery.recordFragmentRecovery(storage, binding, draft, []);
  const raw = [...storage.values.values()].join("");
  assert.ok(!raw.includes("Visible") && !raw.includes("fixture@") && !raw.includes("Different"));
  const record = recovery.findFragmentRecovery(storage, binding);
  const list = async (_path, offset) => ({ source_sha256: sha, offset, conversations: [{ id: fragment.conversation_id }] });
  const result = await recovery.compareFragmentRecovery(record, existingSha, "export.json", sha, list,
    async () => fragment, async () => ({ path: binding.path, content: existing }), () => true);
  assert.equal(result.expected, draft.note);
  assert.equal(result.existing, existing);
  recovery.forgetFragmentRecovery(storage, binding);
  assert.equal(recovery.findFragmentRecovery(storage, binding), undefined);
});
test("rejects source drift, changed notes, stale reviews and corrupt metadata", async () => {
  const { draft, binding, existingSha } = await fixture();
  const storage = store(); recovery.recordFragmentRecovery(storage, binding, draft, []);
  const record = recovery.findFragmentRecovery(storage, binding);
  const list = async (_path, offset) => ({ source_sha256: sha, offset, conversations: [{ id: fragment.conversation_id }] });
  const read = async () => ({ path: binding.path, content: "changed" });
  await assert.rejects(recovery.compareFragmentRecovery(record, existingSha, "export.json", "b".repeat(64), list, async () => fragment, read, () => true));
  await assert.rejects(recovery.compareFragmentRecovery(record, existingSha, "export.json", sha, list, async () => ({ ...fragment, text: "Changed 😀 hi" }), read, () => true));
  await assert.rejects(recovery.compareFragmentRecovery(record, existingSha, "export.json", sha, list, async () => fragment, read, () => true));
  await assert.rejects(recovery.compareFragmentRecovery(record, existingSha, "export.json", sha, list, async () => fragment, read, () => false));
  const key = [...storage.values.keys()][0]; storage.setItem(key, '{"version":1,"records":[{"text":"private"}]}');
  assert.throws(() => recovery.findFragmentRecovery(storage, binding));
  recovery.discardUnreadableFragmentRecovery(storage);
  assert.equal(storage.values.size, 0);
});
