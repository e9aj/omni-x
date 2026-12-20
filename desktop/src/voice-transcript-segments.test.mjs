import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(file, dependencies = {}) {
  const source = readFileSync(new URL(`./${file}`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, key => {
    if (!(key in dependencies)) throw new Error(key);
    return dependencies[key];
  });
  return module.exports;
}
const { voiceTranscriptionReview } = load("voice-transcription-review.ts");
const segments = [{ start: 0, end: 0.5, text: "First" }, { start: 0.5, end: 1, text: "Second" }];

test("timestamp cues must be bounded, ordered and exactly match the local text", () => {
  assert.deepEqual(voiceTranscriptionReview("test.wav", "First Second", segments).segments, segments);
  assert.deepEqual(voiceTranscriptionReview("test.wav", "First Second", null), { source: "test.wav", text: "First Second" });
  for (const invalid of [[{ ...segments[0], start: NaN }], [{ ...segments[0], end: 1801 }],
    [segments[1], segments[0]], [{ ...segments[0], text: "Other" }], Array(2001).fill(segments[0])]) {
    assert.throws(() => voiceTranscriptionReview("test.wav", "First Second", invalid));
  }
});

test("selected cues require a fresh comparison and only stage the selected text", () => {
  const slots = [];
  let cursor = 0;
  const react = {
    useState(initial) {
      const index = cursor++;
      if (!(index in slots)) slots[index] = initial;
      return [slots[index], value => { slots[index] = value; }];
    },
    useRef(initial) {
      const index = cursor++;
      if (!(index in slots)) slots[index] = { current: initial };
      return slots[index];
    },
  };
  const jsx = (type, props) => ({ type, props });
  const merge = load("voice-transcript-merge.ts");
  const { VoiceTranscriptMergeReview } = load("VoiceTranscriptMergeReview.tsx", {
    react, "react/jsx-runtime": { jsx, jsxs: jsx, Fragment: Symbol.for("fragment") },
    "./voice-transcript-merge": merge, "./VoiceTranscriptSegments": { VoiceTranscriptSegments: "segments" },
  });
  function find(node, predicate) {
    if (Array.isArray(node)) return node.map(child => find(child, predicate)).find(Boolean);
    if (!node || typeof node !== "object") return undefined;
    return predicate(node) ? node : find(node.props?.children, predicate);
  }
  const applied = [];
  const review = voiceTranscriptionReview("test.wav", "First Second", segments);
  const render = () => { cursor = 0; return VoiceTranscriptMergeReview({ review, transcript: "", disabled: false,
    onApply: text => applied.push(text), onDiscard: () => {} }); };
  const button = (tree, text) => find(tree, n => n.type === "button" && n.props.children === text).props;
  button(render(), "Compare transcription").onClick();
  find(render(), n => n.type === "segments").props.onSelect([1]);
  assert.equal(find(render(), n => n.type === "button" && n.props.children === "Apply reviewed changes"), undefined);
  button(render(), "Compare again").onClick();
  button(render(), "Apply reviewed changes").onClick();
  assert.deepEqual(applied, ["Second"]);
});
