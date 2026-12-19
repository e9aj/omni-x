import { strict as assert } from "node:assert";
import { webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import ts from "typescript";

if (!globalThis.crypto) Object.defineProperty(globalThis, "crypto", { value: webcrypto });
const source = readFileSync(new URL("./screen-note-recovery.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { fingerprintScreenNote, exactScreenNoteReadback, isExplicitMissingScreenNote, readScreenNoteRecovery, screenNoteDestinationAvailable, screenNoteRecoveryMatches, SCREEN_NOTE_RECOVERY_KEY, writeScreenNoteRecovery } = module.exports;

const path = "screen/review.md";
const content = "# Synthetic review\n\nPrivate-looking text λ must not remain in the recovery lock.\n";
const note = await fingerprintScreenNote(path, content);
assert.deepEqual(Object.keys(note).sort(), ["note_bytes", "note_sha256", "path"]);
assert.equal(note.note_bytes, new TextEncoder().encode(content).length);
assert.equal(note.note_sha256.length, 64);
assert.equal(JSON.stringify(note).includes("Private-looking"), false);
assert.equal((await fingerprintScreenNote("screen/unicode.md", "😀".repeat(20_000))).note_bytes, 80_000);
await assert.rejects(() => fingerprintScreenNote("screen/oversized.md", "a".repeat(100_001)), /No Brain note creation was attempted/);
assert.equal(await exactScreenNoteReadback(note, { path, content }), true);
assert.equal(await exactScreenNoteReadback(note, { path, content: content.replace("λ", "x") }), false);
assert.equal(await exactScreenNoteReadback(note, { path: "screen/other.md", content }), false);
assert.equal(await exactScreenNoteReadback({ ...note, note_bytes: 0 }, { path, content }), false);
assert.equal(await exactScreenNoteReadback({ ...note, note_sha256: "bad" }, { path, content }), false);
assert.equal(screenNoteDestinationAvailable("", [], ""), false);
assert.equal(screenNoteDestinationAvailable(path, [], ""), true);
assert.equal(screenNoteDestinationAvailable("SCREEN/REVIEW.MD", [note], ""), false);
assert.equal(screenNoteDestinationAvailable("screen/other.md", [note], ""), true);
assert.equal(screenNoteDestinationAvailable("SCREEN/REVIEW.MD", [], path), false);
assert.equal(screenNoteDestinationAvailable("cafe\u0301.md", [{ ...note, path: "café.md" }], ""), false);
assert.equal(isExplicitMissingScreenNote(new Error("Brain note not found")), true);
assert.equal(isExplicitMissingScreenNote(new Error("Network failed")), false);
const values = new Map();
const store = {
  getItem: (key) => values.get(key) ?? null,
  setItem: (key, value) => values.set(key, value),
  removeItem: (key) => values.delete(key),
};
assert.deepEqual(readScreenNoteRecovery(store), []);
writeScreenNoteRecovery(store, [note]); // durable lock before any create-only call
assert.equal(values.get(SCREEN_NOTE_RECOVERY_KEY).includes("Private-looking"), false);
assert.deepEqual(readScreenNoteRecovery(store), [note]); // fresh application process
assert.equal(screenNoteRecoveryMatches(readScreenNoteRecovery(store), [note]), true);
assert.equal(screenNoteRecoveryMatches(readScreenNoteRecovery(store), []), false);
assert.equal(screenNoteRecoveryMatches(readScreenNoteRecovery(store), [{ ...note, note_bytes: note.note_bytes + 1 }]), false);
assert.equal(screenNoteDestinationAvailable("SCREEN/REVIEW.MD", readScreenNoteRecovery(store), ""), false);
writeScreenNoteRecovery(store, []); // only after exact readback or explicit missing-note result
assert.equal(store.getItem(SCREEN_NOTE_RECOVERY_KEY), null);
values.set(SCREEN_NOTE_RECOVERY_KEY, JSON.stringify({ version: 1, notes: [{ ...note, content }] }));
assert.throws(() => readScreenNoteRecovery(store), /unreadable/);
values.set(SCREEN_NOTE_RECOVERY_KEY, JSON.stringify({ version: 1, notes: [note, { ...note, path: "SCREEN/REVIEW.MD" }] }));
assert.throws(() => readScreenNoteRecovery(store), /unreadable/);
assert.throws(() => writeScreenNoteRecovery({ ...store, setItem: () => { throw new Error("quota"); } }, [note]), /quota/);
console.log("screen note recovery checks passed");
