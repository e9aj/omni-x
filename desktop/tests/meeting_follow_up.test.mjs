import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

async function loadModule(path, imports = {}) {
  const source = await readFile(new URL(path, import.meta.url), "utf8");
  let js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  for (const [specifier, url] of Object.entries(imports)) js = js.replaceAll(`"${specifier}"`, `"${url}"`);
  const url = `data:text/javascript;base64,${Buffer.from(js).toString("base64")}`;
  return { module: await import(url), url };
}
const minutes = await loadModule("../src/meeting-minutes.ts");
const follow = (await loadModule("../src/meeting-follow-up.ts", { "./meeting-minutes": minutes.url })).module;
const source = "Decision: Use local storage\nAction: Review access\nOpen question: Who owns the review?";
const items = minutes.module.extractMeetingMinutes(source).items.map((item, index) => ({ ...item, reviewed: index !== 1 }));

test("follow-up uses only checked local items without inventing an owner or recipients", () => {
  const draft = follow.prepareMeetingFollowUp("Planning", items, source, source);
  assert.match(draft, /Decisions noted:\n- Use local storage/);
  assert.match(draft, /Open questions:\n- Who owns the review\?/);
  assert.doesNotMatch(draft, /Review access|^To:/m);
  assert.match(draft, /Kind regards,$/);
});

test("stale and unreviewed source cannot produce a follow-up", () => {
  assert.throws(() => follow.prepareMeetingFollowUp("Planning", items, source, source + " changed"));
  assert.throws(() => follow.prepareMeetingFollowUp("Planning", items.map(item => ({ ...item, reviewed: false })), source, source));
  assert.throws(() => follow.prepareMeetingFollowUp("Planning", [{ ...items[0], text: "line\nbreak" }], source, source));
});

test("changing source, title or reviewed items invalidates the exact draft review", () => {
  const key = follow.meetingFollowUpReviewKey("Planning", items, source, source);
  assert.notEqual(key, follow.meetingFollowUpReviewKey("Other", items, source, source));
  assert.notEqual(key, follow.meetingFollowUpReviewKey("Planning", items, source, source + " changed"));
  assert.notEqual(key, follow.meetingFollowUpReviewKey("Planning", items.map(item => ({ ...item, reviewed: false })), source, source));
  assert.notEqual(key, follow.meetingFollowUpReviewKey("Planning", items.map(item => ({ ...item, text: item.text + " edited" })), source, source));
});

test("edited drafts remain inert in a correctly bounded Markdown fence", () => {
  const draft = "Subject: Check\n\n```\n<script>untrusted</script>\n```";
  const document = follow.meetingFollowUpStudioDraft(draft);
  assert.ok(document.includes("````text\n" + draft + "\n````"));
  assert.throws(() => follow.meetingFollowUpStudioDraft("bad\u0000text"));
  assert.throws(() => follow.meetingFollowUpStudioDraft("x".repeat(24_001)));
});
