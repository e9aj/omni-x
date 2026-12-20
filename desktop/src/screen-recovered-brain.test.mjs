import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (id) => {
    if (!(id in dependencies)) throw new Error(`Unexpected dependency: ${id}`);
    return dependencies[id];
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
const notes = load("screen-note-recovery");
const brain = load("screen-recovered-brain", { "./screen-recovered-draft": draft, "./screen-note-recovery": notes });
const source = draft.newRecoveredScreenDraft({ sha256: "a".repeat(64), text: "Reviewed public text" }, 1);
const path = "imports/recovered.md";
const review = brain.prepareRecoveredBrainReview(source, path);
assert.match(review.handoff.payload, /origin and accuracy are unverified/);
assert.equal(brain.recoveredBrainReviewMatches(review, source, path), true);
assert.equal(brain.recoveredBrainReviewMatches(review, { ...source, revision: 2 }, path), false);
assert.equal(brain.recoveredBrainReviewMatches(review, { ...source, text: "Edited" }, path), false);
assert.equal(brain.recoveredBrainReviewMatches(review, source, "other.md"), false);
assert.equal(brain.recoveredBrainReviewMatches({ ...review, handoff: { ...review.handoff, payload: "changed" } }, source, path), false);
assert.throws(() => brain.prepareRecoveredBrainReview({ ...source, text: "password=example" }, path));
for (const invalid of ["../x.md", "/x.md", "con.md", "imports//x.md", "attachments/x.md", "x.txt", "x\\y.md"]) {
  assert.throws(() => brain.recoveredBrainPath(invalid));
}
await brain.requireMissingRecoveredScreenNote(path, async () => { throw "Brain note not found"; }, () => true);
await assert.rejects(brain.requireMissingRecoveredScreenNote(path, async () => ({ path, content: "existing" }), () => true));
await assert.rejects(brain.requireMissingRecoveredScreenNote(path, async () => { throw "connection failed"; }, () => true));
let current = true;
await assert.rejects(brain.requireMissingRecoveredScreenNote(path, async () => { current = false; throw "Brain note not found"; }, () => current));
console.log("Recovered screenshot Brain review checks passed");
