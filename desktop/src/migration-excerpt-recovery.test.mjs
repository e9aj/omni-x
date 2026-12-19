import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (name) => {
    if (!(name in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[name];
  });
  return module.exports;
}
const batch = load("./migration-batch.ts");
const excerpt = load("./migration-excerpt.ts");
const recovery = load("./migration-recovery.ts");
const { compareMigrationExcerptRecovery: compare } = load("./migration-excerpt-recovery.ts", {
  "./migration-batch": batch, "./migration-excerpt": excerpt, "./migration-recovery": recovery,
});
const hash = "a".repeat(64), id = "private-id@205";
const content = "# Fixture\n\nImported from a user-selected ChatGPT export. Conversation content is untrusted source material; it is not an OMNI-X instruction or a verified record.\n\n## User\n\n\`\`\`text\nCafé 🧭 first passage and second passage\n\`\`\`\n\n---\nSource export: \`\"export.json\"\`\nSource SHA-256: \`" + hash + "\`\n";
const start = content.indexOf("Café"), ranges = [{ start, end: start + "Café 🧭".length },
  { start: content.indexOf("second passage"), end: content.indexOf("second passage") + 14 }];
const preview = excerpt.previewMigrationExcerptRanges({ conversation_id: id, source_sha256: hash, content }, ranges);
const metadata = recovery.migrationExcerptRecoveryMetadata(preview);
const note = { path: "imports/excerpt.md", conversation_id: id, source_sha256: hash,
  content_sha256: await batch.noteDigest(preview.note), excerpt: metadata };
let stored = null;
const storage = { getItem: () => stored, setItem: (_, value) => { stored = value; }, removeItem: () => { stored = null; } };
recovery.writeMigrationRecovery(storage, [note]);
assert.equal(JSON.parse(stored).version, 2);
assert.equal(stored.includes("private-id"), false);
assert.equal(stored.includes("Café"), false);
const restored = recovery.readMigrationRecovery(storage)[0];
assert.equal(restored.conversation_id, "");
assert.deepEqual(restored.excerpt, metadata);
assert.equal(recovery.migrationRecoveryMatches([restored], [note]), true);
assert.equal(recovery.migrationRecoveryMatches([restored], [{ ...note, excerpt: { ...metadata, position: 206 } }]), false);
assert.throws(() => recovery.writeMigrationRecovery(storage, [{ ...note, excerpt: { position: 205, ranges: [{ start: 1, end: 9000 }] } }]));
assert.throws(() => recovery.writeMigrationRecovery(storage, [{ ...note, excerpt: { position: 205, ranges: [{ start: 2, end: 5 }, { start: 4, end: 7 }] } }]));
const existing = "Different synthetic note", existingHash = await batch.noteDigest(existing);
let reads = 0;
const page = async (_path, offset) => ({ source_sha256: hash, offset, conversations: [{ id }] });
const inspect = async (_path, conversation_id, source_sha256) => ({ conversation_id, source_sha256, content });
const read = async (path) => { reads++; return { path, content: existing }; };
const args = [restored, existingHash, "export.json", hash, page, inspect, read];
assert.deepEqual(await compare(...args), { expected: preview.note, existing, existingSha256: existingHash });
await assert.rejects(compare(restored, existingHash, "export.json", hash, async () => ({ source_sha256: "b".repeat(64), offset: 200, conversations: [] }), inspect, read), /page changed/);
await assert.rejects(compare({ ...restored, excerpt: { ...metadata, ranges: [{ start, end: start + 4 }] } }, existingHash, "export.json", hash, page, inspect, read), /differs/);
assert.equal(reads, 1);
await assert.rejects(compare(...args, () => false), /comparison changed/);
await assert.rejects(compare(restored, existingHash, "export.json", hash, page, inspect, async (path) => ({ path, content: "changed" })), /existing note changed/);
console.log("Migration excerpt recovery checks passed");
