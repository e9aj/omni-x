import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./migration-long-message.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { checkedLongMessageFragment: checked, previewLongMessageDraft: preview, recheckLongMessageDraft: recheck } = module.exports;
const id = "fixture@2", sha = "a".repeat(64), text = "A😀B\n~~~\n```\nprivate remainder";
const fragment = { conversation_id: id, source_sha256: sha, index: 4, offset: 24000, total: 24000 + Array.from(text).length,
  next_offset: null, role: "user", text };
test("selects only reviewed complete characters with literal fencing and rechecks exact page", () => {
  assert.deepEqual(checked(fragment, id, sha, 4, 24000), fragment);
  const draft = preview(fragment, 0, text.indexOf("private"));
  assert.match(draft.note, /Message 5 · user/);
  assert.ok(draft.note.includes("A😀B") && !draft.note.includes("private remainder"));
  assert.equal(recheck(draft, { ...fragment }).note, draft.note);
  assert.throws(() => preview(fragment, 0, 2), /complete/);
  assert.throws(() => recheck(draft, { ...fragment, text: text.replace("A", "Z") }), /changed/);
});
test("rejects invalid bindings, roles, sizes, ranges and malformed Unicode", () => {
  for (const value of [{ ...fragment, role: "tool" }, { ...fragment, source_sha256: "b".repeat(64) },
    { ...fragment, next_offset: 32000 }, { ...fragment, text: text + "\ud800" }, { ...fragment, extra: "private" }]) {
    assert.throws(() => checked(value, id, sha, 4, 24000));
  }
  assert.throws(() => checked(fragment, id, sha, 4, 24001));
  assert.throws(() => preview(fragment, 0, 0));
});
