import assert from "node:assert/strict";
import test from "node:test";
import { compareUpdateVersion } from "./update-version-comparison.ts";

test("compares release and prerelease precedence without treating build metadata as a version", () => {
  const versions = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.10.0", "2.0.0"];
  for (let i = 1; i < versions.length; i++) {
    assert.equal(compareUpdateVersion(versions[i], versions[i - 1]), "newer");
    assert.equal(compareUpdateVersion(versions[i - 1], versions[i]), "older");
  }
  assert.equal(compareUpdateVersion("1.0.0+one", "1.0.0+two"), "same");
});

test("fails closed for missing, malformed and ambiguous versions", () => {
  for (const version of [null, "", "1.2", "01.2.3", "1.2.3-01", "1.2.3-a..b", "1.2.3 ", "1.2.3\n", "x".repeat(129)]) {
    assert.equal(compareUpdateVersion(version, "1.2.3"), "unknown");
    assert.equal(compareUpdateVersion("1.2.3", version), "unknown");
  }
});
