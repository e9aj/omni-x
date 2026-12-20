import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./studio-draft-checkpoints.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { captureStudioDraft: capture, reviewStudioDraftRestore: review, applyStudioDraftRestore: restore, STUDIO_DRAFT_CHECKPOINT_LIMIT: limit } = module.exports;
const draft = { title: "Synthetic draft", content: "First body", origin: "brain", sourcePath: "notes/source.md" };

test("restoring preserves the current draft and never changes its source or destination", () => {
  const history = capture([], draft);
  assert.equal(capture(history, draft), history);
  const current = { ...draft, title: "Edited title", content: "Second body" };
  const preview = review(history, history[0].id, current);
  const result = restore(history, preview, current);
  assert.deepEqual(result.draft, draft);
  assert.deepEqual(result.history[1].draft, current);
  assert.equal(history.length, 1);
  assert.deepEqual(restore(result.history, review(result.history, 2, result.draft), result.draft).draft, current);
});

test("changed drafts, source changes, removed checkpoints and modified previews are rejected", () => {
  const history = capture([], draft), current = { ...draft, content: "Edited" };
  const preview = review(history, 1, current);
  assert.throws(() => restore(history, preview, { ...current, content: "Changed again" }), /changed/);
  assert.throws(() => restore(history, preview, { ...current, sourcePath: "notes/other.md" }), /source/);
  assert.throws(() => restore([], preview, current), /source/);
  assert.throws(() => restore(history, { ...preview, previous: { ...draft, content: "tampered" } }, current), /changed/);
  assert.throws(() => review(history, 1, { ...current, origin: "local", sourcePath: "" }), /source/);
});

test("bounded checkpoints do not evict prior drafts or discard the current draft", () => {
  let history = [];
  for (let i = 0; i < limit; i++) history = capture(history, { ...draft, content: `Version ${i}` });
  assert.throws(() => capture(history, draft), /limit/);
  const current = { ...draft, content: "New unsaved work" };
  assert.throws(() => restore(history, review(history, 1, current), current), /limit/);
  assert.equal(history.length, limit);
  assert.throws(() => capture([], { ...draft, content: "x".repeat(100001) }), /limits/);
});
