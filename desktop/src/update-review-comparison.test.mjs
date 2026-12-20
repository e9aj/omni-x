import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (key) => {
    if (!(key in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[key];
  });
  return module.exports;
}
const versions = load("./update-version-comparison.ts");
const { compareVerifiedUpdates } = load("./update-review-comparison.ts", { "./update-version-comparison": versions });

const record = (version = "1.2.3", sha256 = "a".repeat(64), fingerprint = "b".repeat(64)) => ({
  fingerprint, manifest: { schema: 1, product: "OMNI-X", platform: "windows-x86_64", version,
    artifact_name: "omnix.exe", artifact_size: 10, sha256 },
});

test("compares two verified records under the same supplied key", () => {
  const reference = record();
  assert.deepEqual(compareVerifiedUpdates(reference, record()), {
    sameKey: true, version: "same", sameArtifactBytes: true, sameArtifactName: true, conflictingVersion: false,
  });
  assert.equal(compareVerifiedUpdates(reference, record("1.2.4", "c".repeat(64))).version, "newer");
  assert.equal(compareVerifiedUpdates(reference, record("1.2.2")).version, "older");
  assert.equal(compareVerifiedUpdates(reference, record("1.2.3", "c".repeat(64))).conflictingVersion, true);
  assert.equal(compareVerifiedUpdates(reference, { ...reference, manifest: { ...reference.manifest, artifact_size: 11 } }).conflictingVersion, true);
  assert.equal(compareVerifiedUpdates(reference, { ...reference, manifest: { ...reference.manifest, artifact_name: "other.exe" } }).sameArtifactName, false);
});

test("does not report same-key version conflicts across distinct supplied keys", () => {
  const result = compareVerifiedUpdates(record(), record("1.2.3", "c".repeat(64), "d".repeat(64)));
  assert.equal(result.sameKey, false);
  assert.equal(result.conflictingVersion, false);
  assert.equal(compareVerifiedUpdates(record(), record("not-semver")).version, "unknown");
});
