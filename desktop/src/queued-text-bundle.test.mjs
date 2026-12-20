import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./queued-note-attachment.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { validateSelectedQueueFiles: validate, matchesQueuedTextFiles: matches, queuedNoteReferences: refs,
  sameQueuedAttachment: same, readQueuedNoteDraft: draft } = module.exports;
const file = (name, content) => ({ name, content, sha256: createHash("sha256").update(content).digest("hex") });
const files = [file("one.txt", "First"), file("two.md", "Second")];
const metadata = files.map(f => ({ path: f.name, sha256: f.sha256, bytes: Buffer.byteLength(f.content) }));
const bundle = { version: 4, files: metadata };
assert.equal(validate(files), true);
assert.equal(validate([files[0], { ...files[1], name: "ONE.TXT" }]), false);
assert.equal(validate([file("one.txt", "a".repeat(4000)), file("two.txt", "b".repeat(4000)), file("three.txt", "c")]), false);
assert.equal(matches(bundle, files), true);
assert.equal(matches(bundle, [...files].reverse()), false);
assert.equal(same(bundle, { version: 4, files: [...metadata].reverse() }), false);
assert.equal(matches({ version: 3, file: metadata[0] }, [files[0]]), true);
assert.deepEqual(refs(bundle), metadata);
const read = async path => ({ path, content: files.find(file => file.name === path).content });
const text = await draft("Review", bundle, read);
assert.ok(text.indexOf("First") < text.indexOf("Second"));
await assert.rejects(draft("Review", bundle, async path => ({ path, content: "changed" })), /changed/);
assert.throws(() => refs({ version: 4, files: [metadata[0], metadata[0]] }));
console.log("Queued text bundle checks passed");
