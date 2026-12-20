import { strict as assert } from "node:assert";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
const source = readFileSync(new URL("./queue-local-text-file.ts", import.meta.url), "utf8");
const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", output)(module, module.exports);
const { inspectQueueTextFile } = module.exports;
function file(name, content) {
  const bytes = new TextEncoder().encode(content);
  return { name, size: bytes.length, arrayBuffer: async () => bytes.buffer };
}
const content = "Synthetic café 🧭";
assert.deepEqual(await inspectQueueTextFile(file("meeting.md", content)), {
  name: "meeting.md", content, sha256: createHash("sha256").update(content).digest("hex"),
});
const windowsText = "First line\r\nSecond line\r\n";
assert.equal((await inspectQueueTextFile(file("windows.txt", windowsText))).content, windowsText);
for (const invalid of [file("../outside.md", content), file("notes.exe", content), file("empty.txt", ""),
  file("large.txt", "x".repeat(4001)), file("control.txt", "bad\0text"),
  { name: "broken.txt", size: 1, arrayBuffer: async () => new Uint8Array([255]).buffer },
  { name: "changed.txt", size: 2, arrayBuffer: async () => new Uint8Array([65]).buffer }]) {
  await assert.rejects(inspectQueueTextFile(invalid));
}
console.log("local queued text file checks passed");
