import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
function load(name, require = () => { throw new Error("Unexpected dependency"); }) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, require);
  return module.exports;
}
const batch = load("./migration-batch.ts");
const { rebindMigrationProvenance: rebind } = load("./migration-provenance-recovery.ts");
const { compareMigrationRecovery: compare } = load("./migration-recovery-comparison.ts", () => batch);
const hash = "a".repeat(64);
const footer = path => `\n\n---\nSource export: \`${JSON.stringify(path)}\`\nSource SHA-256: \`${hash}\`\n`;
const expected = "Original note" + footer("old.json");
const note = { path: "imports/note.md", source_sha256: hash, content_sha256: await batch.noteDigest(expected) };
const existing = "Edited note";
const existingHash = await batch.noteDigest(existing);
const inspect = async (path, id, source) => ({
  conversation_id: id, source_sha256: source, content: rebind("Original note" + footer(path), path, "old.json", source),
});
const read = async path => ({ path, content: existing });
assert.equal((await compare(note, existingHash, "new.json", hash, "fixture@0", inspect, read)).expected, expected);
await assert.rejects(compare(note, existingHash, "new.json", hash, "fixture@0",
  async (path, id, source) => ({ conversation_id: id, source_sha256: source,
    content: rebind("Changed note" + footer(path), path, "old.json", source) }), read), /does not match/);
console.log("Moved migration recovery checks passed");
