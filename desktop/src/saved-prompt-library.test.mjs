import assert from "node:assert/strict";
import test from "node:test";
import { readSavedPromptLibrary, writeSavedPromptLibrary, SAVED_PROMPTS_KEY } from "./saved-prompt-library.ts";

const one = { id: "12345678-1234-1234-1234-123456789012", name: "Example", text: "Synthetic prompt" };
function store(initial = JSON.stringify([one])) {
  let raw = initial;
  const calls = { reads: 0, writes: 0 };
  return { calls, getItem(key) { assert.equal(key, SAVED_PROMPTS_KEY); calls.reads++; return raw; },
    setItem(key, value) { assert.equal(key, SAVED_PROMPTS_KEY); calls.writes++; raw = value; } };
}

test("opening and closing a library never writes the persisted list", () => {
  const storage = store();
  assert.deepEqual(storage.calls, { reads: 0, writes: 0 });
  const loaded = readSavedPromptLibrary(storage);
  assert.deepEqual(loaded.items, [one]);
  assert.deepEqual(storage.calls, { reads: 1, writes: 0 });
});

test("open, edit, close and reopen only writes the explicit edit", () => {
  const storage = store();
  const loaded = readSavedPromptLibrary(storage);
  const source = writeSavedPromptLibrary(storage, loaded.source, [{ ...one, text: "Edited synthetic prompt" }]);
  assert.equal(storage.calls.writes, 1);
  const reopened = readSavedPromptLibrary(storage);
  assert.equal(reopened.source, source);
  assert.equal(reopened.items[0].text, "Edited synthetic prompt");
  assert.equal(storage.calls.writes, 1);
});

test("explicit edits persist only against the loaded snapshot", () => {
  const storage = store();
  const loaded = readSavedPromptLibrary(storage);
  const next = writeSavedPromptLibrary(storage, loaded.source, []);
  assert.deepEqual(readSavedPromptLibrary(storage).items, []);
  assert.throws(() => writeSavedPromptLibrary(storage, loaded.source, [one]), /changed/);
  assert.equal(next, "[]");
  assert.equal(storage.calls.writes, 1);
});

test("invalid stored data is preserved without an implicit repair", () => {
  for (const raw of ["not json", "{}", JSON.stringify([one, one]), "x".repeat(160001)]) {
    const storage = store(raw);
    assert.throws(() => readSavedPromptLibrary(storage));
    assert.equal(storage.calls.writes, 0);
  }
});

test("failed persistence is surfaced", () => {
  const storage = store();
  const loaded = readSavedPromptLibrary(storage);
  storage.setItem = () => { throw new Error("quota"); };
  assert.throws(() => writeSavedPromptLibrary(storage, loaded.source, []));
  assert.deepEqual(readSavedPromptLibrary(storage).items, [one]);
});
