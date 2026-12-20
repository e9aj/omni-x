import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./voice-transcription-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const review = module.exports.voiceTranscriptionReview;
assert.deepEqual(review("meeting.wav", "  local text\n"), { source: "meeting.wav", text: "local text" });
for (const [path, text] of [["", "text"], ["x".repeat(501), "text"], ["a", ""], ["a", "x".repeat(100001)], ["a", "bad\0text"], ["a", null]]) {
  assert.throws(() => review(path, text));
}
