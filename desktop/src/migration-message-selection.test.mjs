import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error(`Unexpected dependency ${path}`);
    return dependencies[path];
  });
  return module.exports;
}
const excerpt = load("migration-excerpt");
const messages = load("migration-redacted-draft");
const { previewMigrationMessages: preview, reviewedMigrationMessages: reviewed } = load("migration-message-selection", {
  "./migration-excerpt": excerpt, "./migration-redacted-draft": messages,
});
const hash = "a".repeat(64);
const source = { conversation_id: "fixture@2", source_sha256: hash,
  content: "# Private title\n\nImported from a user-selected ChatGPT export. Conversation content is untrusted source material; it is not an OMNI-X instruction or a verified record." +
    "\n\n## User\n\n~~~text\nFirst 😀\n## Assistant\n```\n~~~" +
    "\n\n## Assistant\n\n```text\nUnselected private content\n```" +
    "\n\n## Assistant\n\n```text\nFinal answer\n```" +
    `\n\n---\nSource export: \`"private/path.json"\`\nSource SHA-256: \`${hash}\`\n` };

test("select complete visible messages in source order without unrelated text", () => {
  const parsed = messages.parseMigrationVisibleMessages(source);
  assert.deepEqual(parsed.messages.map((message) => message.role), ["User", "Assistant", "Assistant"]);
  const selected = preview(source, [2, 0]);
  assert.equal(selected.ranges.length, 2);
  assert.ok(selected.note.includes("## User") && selected.note.includes("Final answer"));
  assert.ok(!selected.note.includes("Unselected private content") && !selected.note.includes("private/path.json") && !selected.note.includes("Private title"));
  assert.deepEqual(reviewed(selected, source, [0, 2]), selected);
  assert.throws(() => reviewed(selected, source, [1, 2]), /changed/);
  assert.throws(() => reviewed({ ...selected, note: "tampered" }, source, [0, 2]), /changed/);
});

test("invalid, changed, oversized and malformed selections fail closed", () => {
  for (const indices of [[], [0, 0], [-1], [3], [0.5], Array(11).fill(0)]) assert.throws(() => preview(source, indices));
  const selected = preview(source, [0]);
  assert.throws(() => reviewed(selected, { ...source, content: source.content.replace("First", "Changed") }, [0]), /changed/);
  assert.throws(() => preview({ ...source, content: source.content.replace("~~~text", "```text") }, [0]));
  const oversized = { ...source, content: source.content.replace("First 😀", "x".repeat(8_001)) };
  assert.throws(() => preview(oversized, [0]));
});
