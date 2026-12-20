import assert from "node:assert/strict";
import test from "node:test";
import { persistWorkspaceProfiles, prepareWorkspaceProfileList, requireCompleteWorkspaceProfiles, WORKSPACE_PROFILES_KEY } from "./workspace-profile-persistence.ts";

test("profile loading preserves every unique saved record", () => {
  const profiles = [{ id: "first" }, { id: "second" }];
  assert.equal(requireCompleteWorkspaceProfiles(2, profiles), profiles);
  assert.deepEqual(requireCompleteWorkspaceProfiles(0, []), []);
});

test("partial, duplicate, empty and oversized profile collections cannot be edited", () => {
  for (const [count, profiles] of [
    [2, [{ id: "first" }]],
    [2, [{ id: "same" }, { id: "same" }]],
    [1, [{ id: "" }]],
    [13, Array.from({ length: 13 }, (_, i) => ({ id: String(i) }))],
  ]) assert.throws(() => requireCompleteWorkspaceProfiles(count, profiles), /Existing data was left unchanged/);
});

test("a changed stored snapshot is never overwritten by a stale edit", () => {
  const current = JSON.stringify([{ id: "newer", futureField: true }]);
  const storage = { getItem: key => key === WORKSPACE_PROFILES_KEY ? current : null,
    setItem: () => assert.fail("stale write"), removeItem: () => assert.fail("stale removal") };
  assert.throws(() => persistWorkspaceProfiles(storage, [{ id: "old" }], "[]"), /changed elsewhere/);
});

test("adding or deleting profiles retains unrecognised fields on untouched records", () => {
  const original = { id: "one", name: "Original", future: { privateReference: "retained" } };
  const source = JSON.stringify([original, { id: "two", name: "Removed" }]);
  assert.deepEqual(prepareWorkspaceProfileList(source, [{ id: "one", name: "Normalised" }, { id: "three" }]),
    [original, { id: "three" }]);
  assert.throws(() => prepareWorkspaceProfileList("[null]", []));
});
