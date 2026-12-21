import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, path => {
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
const recovered = load("screen-recovered-draft", {
  "./screen-text-checkpoint": checkpoint, "./screen-text-history": history, "./screen-text-history-review": historyReview,
});
const binding = load("screen-recovered-chat-binding", { "./screen-text-checkpoint": checkpoint });
const chat = load("screen-recovered-chat", {
  "./screen-recovered-draft": recovered, "./screen-recovered-chat-binding": binding,
});
const source = { sha256: "a".repeat(64), text: "Public line\npassword=example" };
let draft = recovered.newRecoveredScreenDraft(source, 1);
assert.throws(() => chat.prepareRecoveredScreenChat(draft), /private patterns/);
draft = recovered.editRecoveredScreenDraft(draft, "Public line\n[REDACTED]");
const review = chat.prepareRecoveredScreenChat(draft);
assert.equal(chat.recoveredScreenChatReviewMatches(review, draft), true);
assert.equal(chat.recoveredScreenChatReviewMatches(review, { ...draft, revision: 2 }), false);
assert.equal(chat.recoveredScreenChatReviewMatches(review, { ...draft, text: "Changed" }), false);
assert.equal(chat.recoveredScreenChatReviewMatches({ ...review, block: "tampered" }, draft), false);
const staged = chat.stageRecoveredScreenChat("Existing draft", review, null);
assert.ok(staged.draft.startsWith("Existing draft\n\n"));
assert.ok(staged.binding.block.includes("untrusted reference"));
assert.equal(chat.recoveredScreenChatMatches(staged.draft, staged.binding), true);
assert.equal(chat.recoveredScreenChatMatches(staged.draft + staged.binding.block, staged.binding), false);
assert.equal(chat.recoveredScreenChatMatches(staged.draft.replace("Public line", "Edited"), staged.binding), false);
const nextReview = chat.prepareRecoveredScreenChat(recovered.editRecoveredScreenDraft(draft, "New reviewed text"));
const next = chat.stageRecoveredScreenChat(staged.draft + "\n\nOther text", nextReview, staged.binding);
assert.ok(next.draft.startsWith("Existing draft\n\n") && next.draft.endsWith("\n\nOther text"));
assert.ok(!next.draft.includes("Public line"));
assert.throws(() => chat.stageRecoveredScreenChat(staged.draft.replace("Public line", "Edited"), nextReview, staged.binding), /changed/);
assert.throws(() => chat.stageRecoveredScreenChat("x".repeat(100_000), review, null), /too long/);
assert.throws(() => chat.stageRecoveredScreenChat("", { ...review, text: "password=example" }, null), /private patterns/);
console.log("Recovered screenshot Chat handoff checks passed");
