import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./voice-transcript-file.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { buildVoiceTranscriptFile: build, parseVoiceTranscriptFile: parse, VOICE_TRANSCRIPT_FILE_LIMIT: limit } = module.exports;

test("local transcript export round trips exact text without device or path metadata", () => {
  const value = { title: "Meeting notes", transcript: "Decision: café\r\nAction: follow up\n", device: "ignored", path: "ignored" };
  const json = build(value);
  assert.deepEqual(parse(json), { title: value.title, transcript: value.transcript });
  assert.deepEqual(Object.keys(JSON.parse(json)), ["format", "status", "title", "transcript"]);
  assert.deepEqual(parse(json.replaceAll("\n", "\r\n")), { title: value.title, transcript: value.transcript });
});

test("untrusted, malformed, oversized and extra-field files are rejected", () => {
  const json = build({ title: "Notes", transcript: "Synthetic text" });
  const original = JSON.parse(json);
  for (const value of [null, [], { ...original, format: "other" }, { ...original, extra: true },
    { ...original, transcript: "bad\0text" }, { ...original, title: "hidden\u202ename" }, { ...original, transcript: "x".repeat(20_001) }]) {
    assert.throws(() => parse(JSON.stringify(value, null, 2)));
  }
  assert.throws(() => parse("x".repeat(limit + 1)));
  assert.throws(() => parse(json.replace('"status":', '"status": "duplicate", "status":')));
  assert.throws(() => build({ title: "", transcript: "text" }));
  assert.throws(() => build({ title: "Notes", transcript: "x\u202etext" }));
});
