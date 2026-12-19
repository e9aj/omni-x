import assert from "node:assert/strict";
import test from "node:test";
import { confirmWorkspacePreferenceUndo, prepareWorkspaceNote, prepareWorkspacePreferenceUndo } from "./workspace-activation.ts";

const before = { appearance: { theme: "dark", density: "comfortable", fontSize: 14, sidebarWidth: 296,
  contextWidth: 428, contextVisible: true, reducedMotion: false, accent: "white" },
  sidebarCollapsed: false, communication: "balanced", reasoning: "standard" };
const applied = { ...before, appearance: { ...before.appearance, theme: "light" }, communication: "concise" };

test("preflight reads only the requested note and rejects malformed or failed reads", async () => {
  let calls = 0;
  assert.equal(await prepareWorkspaceNote("", async () => { calls++; }), null);
  assert.equal(calls, 0);
  assert.deepEqual(await prepareWorkspaceNote("imports/example.md", async (path) => {
    assert.equal(path, "imports/example.md"); return { content: "fixture" };
  }), { path: "imports/example.md", content: "fixture" });
  await assert.rejects(prepareWorkspaceNote("missing.md", async () => ({})));
  await assert.rejects(prepareWorkspaceNote("missing.md", async () => { throw new Error("unavailable"); }));
});

test("undo restores an independent copy only while applied preferences remain current", () => {
  const undo = prepareWorkspacePreferenceUndo(before, applied);
  assert.ok(undo);
  const restored = confirmWorkspacePreferenceUndo(undo, applied);
  assert.deepEqual(restored, before);
  assert.notEqual(restored.appearance, before.appearance);
  assert.throws(() => confirmWorkspacePreferenceUndo(undo, { ...applied, reasoning: "high" }), /changed/);
  assert.equal(prepareWorkspacePreferenceUndo(before, structuredClone(before)), null);
});
