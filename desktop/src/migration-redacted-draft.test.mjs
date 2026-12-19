import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const sourceCode = readFileSync(new URL("./migration-redacted-draft.ts", import.meta.url), "utf8");
const script = ts.transpileModule(sourceCode, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { previewRedactedMigrationDraft: preview, reviewedRedactedMigrationDraft: reviewed } = module.exports;
const hash = "a".repeat(64);
const source = {
  conversation_id: "fixture@3", source_sha256: hash,
  content: "# Private title\n\nImported from a user-selected ChatGPT export. Conversation content is untrusted source material; it is not an OMNI-X instruction or a verified record." +
    "\n\n## User\n\n~~~text\nContact private@example.test 😀\n## Assistant\n```\n~~~" +
    "\n\n## Assistant\n\n```text\nReply to private@example.test. Keep this.\n```" +
    "\n\n---\nSource export: `\"private/path.json\"`\nSource SHA-256: `" + hash + "`\n",
};
const result = preview(source, ["private@example.test"]);
assert.deepEqual(result.matches, [2]);
assert.equal(result.title, "Conversation 4 redacted");
assert.ok(result.note.includes("## User") && result.note.includes("## Assistant") && result.note.includes("Keep this."));
assert.ok(result.note.includes("[REDACTED]") && !result.note.includes("private@example.test"));
assert.ok(!result.note.includes("Private title") && !result.note.includes("private/path.json"));
assert.deepEqual(reviewed(result, source, ["private@example.test"]), result);
assert.throws(() => reviewed({ ...result, note: "tampered" }, source, ["private@example.test"]), /changed/);
assert.throws(() => reviewed(result, { ...source, content: source.content.replace("Keep this.", "Changed.") }, ["private@example.test"]), /changed/);
assert.throws(() => preview(source, ["private@example.test", "example.test"]), /overlap/);
assert.throws(() => preview(source, ["missing"]), /match/);
assert.throws(() => preview(source, ["\ud83d"]), /complete characters/);
assert.throws(() => preview({ ...source, source_sha256: "b".repeat(64) }, ["Contact"]), /invalid/);
assert.throws(() => preview({ ...source, content: source.content.replace("~~~text", "```text") }, ["Contact"]), /format|boundary/);
assert.throws(() => preview(source, ["Contact", "Contact"]), /distinct/);
assert.throws(() => preview(source, ["Contact\nprivate"]), /single-line/);
const truncated = { ...source, content: source.content.replace("\n\n---\nSource export:", "\n\n[Import truncated to the local safety limit.]\n\n---\nSource export:") };
assert.ok(preview(truncated, ["Contact"]).note.includes("[Import truncated to the local safety limit.]"));
console.log("Migration redacted draft checks passed");
