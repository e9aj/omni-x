import assert from "node:assert/strict";
import test from "node:test";
import { resolve } from "node:path";
import { summariseStartupModules } from "../scripts/measure-startup-modules.mjs";

test("startup report counts only static chunks and hides external paths", () => {
  const root = resolve("fixture");
  const bundle = {
    "entry.js": { type: "chunk", isEntry: true, fileName: "entry.js", imports: ["shared.js"],
      dynamicImports: ["deferred.js"], modules: { [resolve(root, "src/App.tsx")]: { renderedLength: 12 } } },
    "shared.js": { type: "chunk", fileName: "shared.js", imports: ["entry.js"],
      modules: { [resolve(root, "../private/file.js")]: { renderedLength: 5 }, "\0virtual": { renderedLength: 2 } } },
    "deferred.js": { type: "chunk", fileName: "deferred.js", imports: [], modules: { deferred: { renderedLength: 100 } } },
  };
  const report = summariseStartupModules(bundle, root);
  assert.equal(report.static_chunks, 2);
  assert.equal(report.rendered_characters, 19);
  assert.deepEqual(report.largest_modules.map(row => row.name), ["src/App.tsx", "external", "virtual"]);
  assert.throws(() => summariseStartupModules({ ...bundle, "shared.js": undefined }, root));
});
