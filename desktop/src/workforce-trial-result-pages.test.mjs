import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-trial-result-pages.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { checkedTrialResultPage } = module.exports;

test("trial pages bind exact snapshots and Unicode code-point offsets", () => {
  const hash = "a".repeat(64);
  const page = { snapshot_sha256: hash, side: "baseline", offset: 0,
    text: "😀".repeat(2000), total_characters: 2001, next_offset: 2000 };
  assert.equal(checkedTrialResultPage(page, hash, "baseline", 0, 2001), page);
  const last = { ...page, offset: 2000, text: "x", next_offset: null };
  assert.equal(checkedTrialResultPage(last, hash, "baseline", 2000, 2001), last);
  for (const change of [{ snapshot_sha256: "b".repeat(64) }, { side: "candidate" },
    { offset: 1 }, { next_offset: 1999 }, { text: "short" }, { total_characters: 2002 }]) {
    assert.throws(() => checkedTrialResultPage({ ...page, ...change }, hash, "baseline", 0, 2001));
  }
});
