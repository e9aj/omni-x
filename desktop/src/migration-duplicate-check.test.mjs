import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const sourceCode = readFileSync(new URL("./migration-duplicate-check.ts", import.meta.url), "utf8");
const script = ts.transpileModule(sourceCode, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireMigrationDuplicateResult: requireResult, requireMigrationBodyReview: requireBodyReview } = module.exports;
const source = { conversation_id: "fixture@0", source_sha256: "a".repeat(64), content: "private text" };
const result = { conversation_id: source.conversation_id, source_sha256: source.source_sha256, folder: "imports",
  matches: ["imports/exact.md"], body_matches: ["imports/old.md"], checked: 2, skipped: 0, complete: true, scope: "selected_folder_exact_note_and_generated_body" };
assert.deepEqual(requireResult(result, source, "imports"), result);
for (const change of [
  { source_sha256: "b".repeat(64) }, { matches: ["other/exact.md"] }, { matches: ["imports/../exact.md"] },
  { matches: ["imports/exact.md", "imports/exact.md"] }, { body_matches: ["imports/exact.md"] },
  { body_matches: ["other/old.md"] }, { checked: 201 }, { skipped: 1, complete: true },
]) assert.throws(() => requireResult({ ...result, ...change }, source, "imports"));
const footer = (path, digest) => `\n\n---\nSource export: \`${JSON.stringify(path)}\`\nSource SHA-256: \`${digest}\`\n`;
const generated = { ...source, content: "body" + footer("new.json", source.source_sha256) };
const old = "body" + footer("old.json", "b".repeat(64));
const note = { path: "imports/old.md", content: old };
assert.equal(requireBodyReview(generated, generated, note.path, note), old);
for (const [fresh, changed] of [
  [{ ...generated, content: "changed" }, note], [generated, { ...note, path: "other.md" }],
  [generated, { ...note, content: "edited" + old }], [generated, { ...note, content: generated.content }],
  [generated, { ...note, content: old + "\n" }], [generated, { ...note, content: old.replace('"old.json"', '"old\\u002ejson"') }],
]) assert.throws(() => requireBodyReview(generated, fresh, note.path, changed));
console.log("migration duplicate review checks passed");
