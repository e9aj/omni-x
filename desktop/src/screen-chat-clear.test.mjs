import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./screen-chat-draft.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { clearStagedScreenChatBlock, screenChatDraftMatchesReview, stageScreenChatBlock } = module.exports;

const reviewed = "Synthetic private-looking screen text";
const staged = stageScreenChatBlock("Unrelated Chat question", reviewed);
const cleared = clearStagedScreenChatBlock(staged.draft, staged.block);
assert.deepEqual(cleared, { draft: "Unrelated Chat question", block: "", outcome: "removed" });
assert.deepEqual(clearStagedScreenChatBlock("Unrelated Chat question", ""),
  { draft: "Unrelated Chat question", block: "", outcome: "none" });

for (const changedDraft of [staged.draft.replace(reviewed, "edited text"), `${staged.draft}\n\n${staged.block}`]) {
  const uncertain = clearStagedScreenChatBlock(changedDraft, staged.block);
  assert.deepEqual(uncertain, { draft: changedDraft, block: staged.block, outcome: "uncertain" });
  assert.equal(screenChatDraftMatchesReview(uncertain.draft, uncertain.block, ""), false);
}
console.log("screen Chat clear checks passed");
