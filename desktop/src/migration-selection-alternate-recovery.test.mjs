import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";

const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const source = readFileSync(new URL(`${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  cache.set(name, module.exports);
  new Function("module", "exports", "require", script)(module, module.exports, (dependency) => {
    assert.match(dependency, /^\.\/migration-[a-z-]+$/);
    return load(dependency);
  });
  cache.set(name, module.exports);
  return module.exports;
}
const batch = load("./migration-batch");
const recovery = load("./migration-recovery");
const excerpts = load("./migration-excerpt");
const fragments = load("./migration-fragment-recovery");
const long = load("./migration-long-message");
const { recoverMigrationSelectionToNewDestination: recover } = load("./migration-selection-alternate-recovery");
const sha = "a".repeat(64), id = "fixture@201", oldPath = "imports/old.md", newPath = "imports/new.md";
const existing = "Different local note", existingSha256 = await batch.noteDigest(existing);
const content = `# Fixture\n\nSelected first and second text\n\n---\nSource export: \`"export.json"\`\nSource SHA-256: \`${sha}\`\n`;
const fragment = { conversation_id: id, source_sha256: sha, index: 3, offset: 24000, total: 24012,
  next_offset: null, role: "assistant", text: "Visible 😀 hi" };

async function fixture(kind) {
  const events = [];
  let note, fragmentRecord;
  if (kind === "excerpt") {
    const start = content.indexOf("first"), second = content.indexOf("second");
    const draft = excerpts.previewMigrationExcerptRanges({ conversation_id: id, source_sha256: sha, content },
      [{ start, end: start + 5 }, { start: second, end: second + 6 }]);
    note = { path: oldPath, conversation_id: "", source_sha256: sha, content_sha256: await batch.noteDigest(draft.note),
      excerpt: recovery.migrationExcerptRecoveryMetadata(draft) };
  } else {
    const draft = long.previewLongMessageDraft(fragment, 0, 7);
    note = { path: oldPath, conversation_id: "", source_sha256: sha, content_sha256: await batch.noteDigest(draft.note) };
    const values = new Map();
    const store = { getItem: k => values.get(k) ?? null, setItem: (k, v) => values.set(k, v), removeItem: k => values.delete(k) };
    fragments.recordFragmentRecovery(store, note, draft, []);
    fragmentRecord = fragments.findFragmentRecovery(store, note);
  }
  let written = false;
  const options = { kind, note, fragmentRecord, existingSha256, sourcePath: "export.json", sourceSha256: sha, destination: newPath,
    isCurrent: () => true,
    readList: async (_path, offset) => ({ source_sha256: sha, offset, conversations: [{ id }] }),
    inspect: async (_path, conversation_id, source_sha256) => ({ conversation_id, source_sha256, content }),
    readFragment: async () => fragment,
    read: async (path) => {
      if (path === oldPath) return { path, content: existing };
      if (!written) throw new Error("Brain note not found");
      return { path, content: options.expected };
    },
    journal: (entry, draft) => { events.push("journal"); assert.equal(entry.path, newPath); assert.equal(!!draft, kind === "fragment"); },
    create: async (conversationId, entry, draft) => {
      events.push("create"); assert.equal(conversationId, id);
      options.expected = draft?.note ?? (excerpts.previewMigrationExcerptRanges({ conversation_id: id, source_sha256: sha, content }, note.excerpt.ranges).note);
      written = true;
      return { path: entry.path, source_sha256: sha, note_sha256: entry.content_sha256, size: new TextEncoder().encode(options.expected).length };
    },
    settle: () => { events.push("settle"); },
  };
  return { options, events };
}
for (const kind of ["excerpt", "fragment"]) {
  test(`${kind} creates only after exact reconstruction and journal`, async () => {
    const { options, events } = await fixture(kind);
    assert.ok(await recover(options) > 0);
    assert.deepEqual(events, ["journal", "create", "settle"]);
  });
  test(`${kind} retains the journal on uncertain create and denies changed source`, async () => {
    const { options, events } = await fixture(kind);
    options.create = async () => { events.push("create"); throw new Error("interrupted"); };
    await assert.rejects(recover(options), /interrupted/);
    assert.deepEqual(events, ["journal", "create"]);
    const stale = await fixture(kind);
    stale.options.sourceSha256 = "b".repeat(64);
    await assert.rejects(recover(stale.options));
    assert.deepEqual(stale.events, []);
  });
  test(`${kind} rejects changed note, occupied destination and cancellation`, async () => {
    for (const change of ["note", "occupied", "cancel", "same"]) {
      const { options, events } = await fixture(kind);
      const read = options.read;
      if (change === "note") options.read = async (path) => ({ path, content: "changed" });
      if (change === "occupied") options.read = async (path) => path === newPath ? { path, content: "occupied" } : read(path);
      if (change === "cancel") options.isCurrent = () => false;
      if (change === "same") options.destination = oldPath.toUpperCase();
      await assert.rejects(recover(options));
      assert.deepEqual(events, []);
    }
  });
}
