import assert from "node:assert/strict";
import test from "node:test";
import { moveScreenTextHistory, recordScreenManualTextChange, recordScreenTextChange } from "./screen-text-history.ts";

test("undo and redo preserve exact reviewed text and branch on a new transformation", () => {
  let history = recordScreenTextChange(null, 2, "private", "[REDACTED]");
  history = recordScreenTextChange(history, 2, "[REDACTED]", "excerpt");
  history = moveScreenTextHistory(history, 2, "excerpt", "undo");
  assert.equal(history.current, "[REDACTED]");
  const redone = moveScreenTextHistory(history, 2, "[REDACTED]", "redo");
  assert.equal(redone.current, "excerpt");
  history = recordScreenTextChange(history, 2, "[REDACTED]", "other");
  assert.deepEqual(history.future, []);
  assert.equal(moveScreenTextHistory(history, 2, "other", "undo").current, "[REDACTED]");
});

test("stale images and manual edits cannot restore previous text", () => {
  const history = recordScreenTextChange(null, 1, "original", "redacted");
  assert.equal(moveScreenTextHistory(history, 2, "redacted", "undo"), null);
  assert.equal(moveScreenTextHistory(history, 1, "edited", "undo"), null);
  const fresh = recordScreenTextChange(history, 2, "edited", "new");
  assert.deepEqual(fresh.past, ["edited"]);
  assert.equal(recordScreenTextChange(history, 1, "redacted", "redacted"), history);
});

test("history is bounded and rejects oversized text", () => {
  let history = null;
  for (let i = 0; i < 15; i++) history = recordScreenTextChange(history, 1, String(i), String(i + 1));
  assert.equal(history.past.length, 10);
  assert.equal(history.past[0], "5");
  assert.equal(recordScreenTextChange(history, 1, "15", "x".repeat(20_001)), null);
});

test("opted-in typing groups a focus session and preserves previous transformations", () => {
  let history = recordScreenTextChange(null, 3, "original", "redacted");
  history = recordScreenManualTextChange(history, 3, "redacted", "redacted A", false);
  history = recordScreenManualTextChange(history, 3, "redacted A", "redacted AB", true);
  assert.deepEqual(history.past, ["original", "redacted"]);
  history = moveScreenTextHistory(history, 3, "redacted AB", "undo");
  assert.equal(history.current, "redacted");
  assert.equal(moveScreenTextHistory(history, 3, "redacted", "redo").current, "redacted AB");
  history = recordScreenManualTextChange(history, 3, "redacted", "new session", false);
  assert.deepEqual(history.future, []);
  assert.equal(moveScreenTextHistory(history, 3, "new session", "undo").current, "redacted");
});

test("typing cannot merge across images, stale text, or oversized values", () => {
  const history = recordScreenManualTextChange(null, 1, "before", "edited", false);
  assert.deepEqual(recordScreenManualTextChange(history, 2, "other image", "new", true).past, ["other image"]);
  assert.deepEqual(recordScreenManualTextChange(history, 1, "other text", "new", true).past, ["other text"]);
  assert.equal(recordScreenManualTextChange(history, 1, "edited", "x".repeat(20_001), true), null);
});
