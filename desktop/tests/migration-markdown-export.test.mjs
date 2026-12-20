import assert from "node:assert/strict";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
const source = readFileSync(new URL("../src/migration-markdown-export.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", js)(module, module.exports);
const { reviewedMigrationMarkdown } = module.exports;
const sourceHash = "a".repeat(64);
const id = "conversation@0";
const content = "# Synthetic α\n\n  preserved text  \n";
const hash = text => createHash("sha256").update(text).digest("hex");
const review = { conversation_id: id, source_sha256: sourceHash, content };
const receipt = { conversation_id: id, source_sha256: sourceHash, content_sha256: hash(content) };

test("exports exact reviewed UTF-8 text only when source, identity and digest agree", async () => {
  assert.equal(await reviewedMigrationMarkdown(review, receipt, sourceHash, id), content);
  for (const [r, p, sha, ident] of [
    [{ ...review, content: content + "changed" }, receipt, sourceHash, id],
    [review, { ...receipt, content_sha256: "0".repeat(64) }, sourceHash, id],
    [review, receipt, "b".repeat(64), id],
    [review, receipt, sourceHash, "other@0"],
    [{ ...review, content: "bad\0text" }, { ...receipt, content_sha256: hash("bad\0text") }, sourceHash, id],
    [{ ...review, content: "\ud800" }, receipt, sourceHash, id],
    [{ ...review, content: "x".repeat(500_001) }, receipt, sourceHash, id],
  ]) await assert.rejects(() => reviewedMigrationMarkdown(r, p, sha, ident));
});
