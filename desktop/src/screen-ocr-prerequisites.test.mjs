import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./screen-ocr-prerequisites.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseScreenOcrPrerequisites, screenOcrPrerequisiteMessage } = module.exports;

const detected = { pillow: true, pytesseract: true, tesseract_executable: true,
  status: "detected", manual_transcription: true };
assert.deepEqual(parseScreenOcrPrerequisites(detected), detected);
assert.match(screenOcrPrerequisiteMessage(detected), /does not prove OCR will succeed/);
const missing = { ...detected, pytesseract: false, tesseract_executable: false, status: "missing_python_packages" };
assert.deepEqual(parseScreenOcrPrerequisites(missing), missing);
assert.match(screenOcrPrerequisiteMessage(missing), /pytesseract, Tesseract executable/);
assert.match(screenOcrPrerequisiteMessage(missing), /transcribe/);
for (const invalid of [{ ...detected, status: "ready" }, { ...detected, manual_transcription: false },
  { ...detected, path: "private-path" }, { ...detected, pillow: "true" }, null]) {
  assert.throws(() => parseScreenOcrPrerequisites(invalid), /invalid/);
}
console.log("screen OCR prerequisite checks passed");
