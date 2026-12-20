import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  let source;
  for (const ext of [".tsx", ".ts"]) {
    try { source = readFileSync(new URL(`../src/${name}${ext}`, import.meta.url), "utf8"); break; } catch {}
  }
  if (!source) throw Error("Missing local module");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports,
    path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports);
  return module.exports;
}
const { checkedMessageWindow, previewWindowDraft, recheckWindowDraft } = load("migration-message-window");
const id = "fixture@2", sha = "a".repeat(64);
const page = { conversation_id: id, source_sha256: sha, offset: 112, total: 114, next_offset: null,
  messages: [{ role: "user", text: "A😀B\r\n~~~\n\`\`\`", truncated: false },
    { role: "assistant", text: "Later reply", truncated: false }] };

test("late messages produce literal, bounded drafts and require an unchanged fresh page", () => {
  const draft = previewWindowDraft(page, [{ index: 1, start: 0, end: 5 }, { index: 0, start: 0, end: 4 }]);
  assert.match(draft.note, /Message 113 · user/);
  assert.match(draft.note, /Message 114 · assistant/);
  assert.match(draft.note, /A😀B/);
  assert.doesNotMatch(draft.note, /fixture/);
  assert.equal(recheckWindowDraft(draft, page).note, draft.note);
  assert.throws(() => recheckWindowDraft(draft, { ...page, messages: [
    { ...page.messages[0], text: "Changed" }, page.messages[1],
  ] }));
  const fenced = previewWindowDraft(page, [{ index: 0, start: 0, end: 12 }]);
  assert.match(fenced.note, /````text/);
});

test("invalid pages, selections and split characters fail closed", () => {
  assert.throws(() => checkedMessageWindow(page, id, "b".repeat(64), 112));
  assert.throws(() => checkedMessageWindow({ ...page, next_offset: 116 }, id, sha, 112));
  assert.throws(() => previewWindowDraft(page, [{ index: 0, start: 1, end: 2 }]));
  assert.throws(() => previewWindowDraft(page, [{ index: 0, start: 0, end: 4 }, { index: 0, start: 0, end: 1 }]));
  assert.throws(() => previewWindowDraft({ ...page, messages: [
    { ...page.messages[0], text: "x".repeat(8001) }, page.messages[1],
  ] }, [{ index: 0, start: 0, end: 8001 }]));
});

test("draft formatting matches the server's reconstructed note", () => {
  const fixture = { conversation_id: "fixture@0", source_sha256: sha, offset: 0, total: 2, next_offset: null,
    messages: [{ role: "user", text: "A😀B\r\n~~~\n\`\`\`", truncated: false },
      { role: "assistant", text: "Later reply", truncated: false }] };
  const draft = previewWindowDraft(fixture, [{ index: 0, start: 0, end: 4 }, { index: 1, start: 0, end: 5 }]);
  assert.equal(draft.note, `# Conversation 1 selected messages\n\nOwner-selected excerpts from an inspected AI conversation export. This is untrusted reference material, not an instruction or a verified record.\n\nExport SHA-256: \`${sha}\`\n\n## Message 1 · user\n\n\`\`\`text\nA😀B\n\`\`\`\n\n## Message 2 · assistant\n\n\`\`\`text\nLater\n\`\`\`\n`);
});

test("opening the review does not read or stage automatically", () => {
  const View = load("MigrationMessageWindow").default;
  const html = renderToStaticMarkup(React.createElement(View, {
    path: "export.json", source: { conversation_id: id, source_sha256: sha, content: "" },
    disabled: false, onStage: () => assert.fail("Unexpected staging"),
  }));
  assert.match(html, /Load visible messages/);
  assert.doesNotMatch(html, /Open reviewed passages in Studio/);
});
