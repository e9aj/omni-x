import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[path];
  });
  return module.exports;
}
const minutes = load("meeting-minutes");
const { parseMeetingMinutesRestore: parse, previewMeetingMinutesRestore: preview,
  restoreReviewedMeetingMinutes: restore } = load("meeting-minutes-restore", { "./meeting-minutes": minutes });
const transcript = "Decision: Use A\nAction: Review draft\nOpen question: When?";
const items = minutes.extractMeetingMinutes(transcript).items.map((item) => ({ ...item, reviewed: true }));
items[1].text = "Review [draft] & <notes>";
const title = "Review #1 & notes";
const raw = minutes.renderReviewedMeetingMinutes(title, items, transcript, transcript);
const wrapped = `# ${title.replace(/[\r\n#]+/g, " ").trim().slice(0, 100)}\n\nThis is a user-edited local artefact. Review its contents before reuse.\n\n${raw}`;
for (const content of [raw, wrapped]) {
  const result = parse(content, transcript);
  assert.equal(result.title, title);
  assert.equal(result.items.length, 3);
  assert.equal(result.items[1].text, items[1].text);
  assert.ok(result.items.every((item) => !item.reviewed));
}
const changedTranscript = transcript.replace("Use A", "Use B");
assert.equal(parse(raw, changedTranscript).items[0].source, "Decision: Use B");
assert.equal(parse(raw, changedTranscript).items[0].reviewed, false);
assert.throws(() => parse(raw, "Unrelated text"), /cannot be matched/);
assert.throws(() => parse(raw + "unexpected", transcript), /unchanged/);
const path = "meetings/minutes.md";
const read = async () => ({ path, content: wrapped });
const checked = await preview(path, transcript, read);
assert.equal((await restore(checked, path, transcript, read)).items.length, 3);
await assert.rejects(restore(checked, path, changedTranscript, read), /changed/);
await assert.rejects(restore(checked, path, transcript, async () => ({ path, content: raw })), /changed/);
await assert.rejects(preview("../outside.md", transcript, read), /valid relative/);
await assert.rejects(preview(path, transcript, async () => ({ path: "other.md", content: raw })), /verified/);
await assert.rejects(preview(path, transcript, read, () => false), /changed/);
console.log("Meeting minutes restore checks passed");
