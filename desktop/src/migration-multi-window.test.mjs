import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error(`Unexpected dependency ${path}`);
    return dependencies[path];
  });
  return module.exports;
}
const windowHelpers = load("migration-message-window");
const { previewMultiWindowDraft: preview, recheckMultiWindowDraft: recheck } =
  load("migration-multi-window", { "./migration-message-window": windowHelpers });
const sha = "a".repeat(64);
function page(offset, overrides = {}) {
  return { conversation_id: "fixture@1", source_sha256: sha, offset, total: 10,
    next_offset: offset + 4 < 10 ? offset + 4 : null,
    messages: Array.from({ length: Math.min(4, 10 - offset) }, (_, index) => ({
      role: index % 2 ? "assistant" : "user", text: `Visible ${offset + index} 😀 private remainder`, truncated: false,
    })), ...overrides };
}
const select = (offset) => ({ window: page(offset), passages: [{ index: 0, start: 0, end: 10 }] });

test("combines only selected visible passages in source order", () => {
  const draft = preview([select(8), select(0), select(4)]);
  assert.deepEqual(draft.pages.map((item) => item.window.offset), [0, 4, 8]);
  assert.match(draft.note, /Message 1 · user/);
  assert.match(draft.note, /Message 5 · user/);
  assert.match(draft.note, /Message 9 · user/);
  assert.ok(!draft.note.includes("private remainder"));
  assert.ok(!draft.note.includes("Visible 1"));
  assert.equal(draft.title, "Conversation 2 selected messages");
});

test("rejects duplicate, mixed, invalid and over-limit selections", () => {
  assert.throws(() => preview([select(0), select(0)]));
  assert.throws(() => preview([select(0), { ...select(4), window: page(4, { source_sha256: "b".repeat(64) }) }]));
  assert.throws(() => preview([select(0), { ...select(4), window: page(4, { conversation_id: "other@1" }) }]));
  assert.throws(() => preview([select(0), { ...select(4), passages: [{ index: 0, start: 0, end: 100 }] }]));
  const long = (offset) => ({ window: page(offset, { messages: Array.from({ length: 4 }, () => ({
    role: "user", text: "x".repeat(5000), truncated: false,
  })) }), passages: [{ index: 0, start: 0, end: 5000 }] });
  assert.throws(() => preview([long(0), long(4)]), /8,000/);
});

test("handoff rechecks every page and rejects changed content or cancelled requests", async () => {
  const draft = preview([select(0), select(4)]);
  const offsets = [];
  const fresh = await recheck(draft, async (offset) => { offsets.push(offset); return page(offset); }, () => true);
  assert.deepEqual(offsets, [0, 4]);
  assert.equal(fresh.note, draft.note);
  await assert.rejects(recheck(draft, async (offset) => {
    const result = page(offset);
    if (offset === 4) result.messages[0].text = "Changed visible text";
    return result;
  }, () => true), /changed/);
  let current = true;
  await assert.rejects(recheck(draft, async (offset) => { current = false; return page(offset); }, () => current), /changed/);
  await assert.rejects(recheck({ ...draft, note: "tampered" }, async (offset) => page(offset), () => true), /changed/);
});
