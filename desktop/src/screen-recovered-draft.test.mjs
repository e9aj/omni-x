import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error(`Unexpected dependency: ${path}`);
    return dependencies[path];
  });
  return module.exports;
}
const redaction = load("screen-redaction");
const scan = load("screen-sensitive-scan", { "./screen-redaction.ts": redaction });
const checkpoint = load("screen-text-checkpoint", { "./screen-sensitive-scan.ts": scan });
const history = load("screen-text-history");
const historyReview = load("screen-text-history-review", { "./screen-text-history": history });
const draft = load("screen-recovered-draft", {
  "./screen-text-checkpoint": checkpoint, "./screen-text-history": history, "./screen-text-history-review": historyReview,
});
const source = { sha256: "a".repeat(64), text: "Public line\npassword=example" };
let state = draft.newRecoveredScreenDraft(source, 1);
assert.throws(() => draft.prepareRecoveredScreenHandoff(state), /private patterns/);
state = draft.editRecoveredScreenDraft(state, "Public line\n[REDACTED]");
const review = draft.prepareRecoveredScreenHandoff(state);
assert.ok(review.payload.includes("untrusted reference material"));
assert.ok(!review.payload.includes("password=example"));
assert.equal(draft.recoveredScreenHandoffMatches(review, state), true);
const altered = draft.editRecoveredScreenDraft(state, "Different text", true);
assert.equal(draft.recoveredScreenHandoffMatches(review, altered), false);
assert.equal(draft.recoveredScreenHandoffMatches(review, { ...state, revision: 2 }), false);
assert.equal(draft.recoveredScreenHandoffMatches(review, { ...state, checkpointSha256: "b".repeat(64) }), false);
assert.equal(draft.recoveredScreenHandoffMatches({ ...review, payload: "tampered" }, state), false);
const undo = historyReview.previewScreenTextHistory(state.history, 1, state.text, "undo", 1);
const restored = draft.restoreRecoveredScreenDraft(state, undo);
assert.equal(restored.text, source.text);
assert.throws(() => draft.prepareRecoveredScreenHandoff(restored), /private patterns/);
assert.throws(() => draft.restoreRecoveredScreenDraft({ ...state, revision: 2 }, undo), /changed/);
assert.equal(source.text, "Public line\npassword=example");
assert.throws(() => draft.editRecoveredScreenDraft(state, "x".repeat(20001)), /limit/);
assert.throws(() => draft.newRecoveredScreenDraft(source, -1), /Invalid/);
console.log("Recovered screenshot text review checks passed");
