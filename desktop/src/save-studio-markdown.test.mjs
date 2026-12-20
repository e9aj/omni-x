import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./save-studio-markdown.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
const calls = [];
let result = true;
const require = name => {
  assert.equal(name, "@tauri-apps/api/core");
  return { invoke: async (...args) => { calls.push(args); if (result instanceof Error) throw result; return result; } };
};
new Function("module", "exports", "require", code)(module, module.exports, require);
const { saveStudioMarkdown } = module.exports;
const text = "# Draft α\r\n\n  exact text\t ";
for (const kind of ["draft", "checklist", "matrix"]) {
  assert.equal(await saveStudioMarkdown(kind, text), true);
  assert.deepEqual(calls.at(-1), ["save_reviewed_studio_markdown", { kind, text }]);
}
const count = calls.length;
for (const [kind, value] of [["other", text], ["draft", ""], ["draft", "bad\0text"], ["draft", "\ud800"], ["draft", "x".repeat(100001)]]) {
  await assert.rejects(saveStudioMarkdown(kind, value));
}
assert.equal(calls.length, count);
result = false;
assert.equal(await saveStudioMarkdown("draft", text), false);
result = new Error("save failed");
await assert.rejects(saveStudioMarkdown("draft", text), /save failed/);
console.log("Reviewed Studio native export checks passed");
