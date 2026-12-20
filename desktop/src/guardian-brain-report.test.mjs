import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (id) => {
    if (!(id in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[id];
  });
  return module.exports;
}
const selected = load("guardian-selected-report");
const api = load("guardian-brain-report", { "./guardian-selected-report": selected });
if (!globalThis.crypto) Object.defineProperty(globalThis, "crypto", { value: webcrypto, configurable: true });
let held = false;
Object.defineProperty(globalThis, "navigator", { configurable: true, value: { locks: {
  async request(_name, _options, callback) {
    if (held) return callback(null);
    held = true;
    try { return await callback({}); } finally { held = false; }
  },
} } });
function storage() {
  const data = new Map();
  return { getItem: (key) => data.get(key) ?? null, setItem: (key, value) => data.set(key, value),
    removeItem: (key) => data.delete(key), data };
}
const assessmentId = "12345678-1234-4234-8234-123456789abc";
const findingId = "12345678-1234-4234-8234-123456789def";
const assessment = { id: assessmentId, updated: 123, findings: [
  { id: findingId, assessment_id: assessmentId, severity: "high", state: "open", title: "Private example" },
] };
const report = selected.selectedGuardianReport(assessment, [findingId], ["title"]);
const path = "guardian/review.md";
function fixture() {
  const store = storage();
  const notes = new Map();
  const read = async (name) => {
    if (!notes.has(name)) throw "Brain note not found";
    return { path: name, content: notes.get(name) };
  };
  const create = async (name, content) => {
    assert.equal(api.readGuardianReportLocks(store).length, 1);
    assert.doesNotMatch([...store.data.values()].join(""), /Private example|selected Guardian findings/);
    if (notes.has(name)) throw new Error("exists");
    notes.set(name, content);
    return { path: name };
  };
  return { store, notes, read, create, report, path, assessment: async () => assessment, isCurrent: () => true };
}
for (const invalid of ["../x.md", "/x.md", "x.txt", "a//b.md", "con.md", "attachments/x.md", "a\\b.md", " x.md"]) {
  assert.throws(() => api.guardianReportPath(invalid));
}
{
  const f = fixture();
  await api.saveGuardianReportToBrain(f);
  assert.equal(f.notes.get(path), report.text);
  assert.deepEqual(api.readGuardianReportLocks(f.store), []);
}
{
  const f = fixture();
  await assert.rejects(api.saveGuardianReportToBrain({ ...f, assessment: async () => ({ ...assessment, updated: 124 }) }));
  await assert.rejects(api.saveGuardianReportToBrain({ ...f, isCurrent: () => false }));
  f.notes.set(path, "existing");
  await assert.rejects(api.saveGuardianReportToBrain(f));
  assert.equal(f.notes.get(path), "existing");
  assert.deepEqual(api.readGuardianReportLocks(f.store), []);
}
{
  const f = fixture();
  await assert.rejects(api.saveGuardianReportToBrain({ ...f, create: async () => { throw new Error("uncertain"); } }));
  const [lock] = api.readGuardianReportLocks(f.store);
  assert.ok(lock);
  assert.deepEqual(await api.inspectGuardianReportLock(f.store, lock, f.read), { state: "absent", sha256: null });
  f.notes.set(path, report.text);
  const exact = await api.inspectGuardianReportLock(f.store, lock, f.read);
  assert.equal(exact.state, "exact");
  f.notes.set(path, "Different local note");
  const different = await api.inspectGuardianReportLock(f.store, lock, f.read);
  assert.equal(different.state, "different");
  await assert.rejects(api.settleGuardianReportLock(f.store, lock, exact.sha256, f.read));
  const review = await api.reviewGuardianReportConflict(f.store, lock, f.read);
  assert.equal(review.content, "Different local note");
  f.notes.set(path, "Changed again");
  await assert.rejects(api.settleGuardianReportLock(f.store, lock, review.sha256, f.read));
  const fresh = await api.reviewGuardianReportConflict(f.store, lock, f.read);
  await api.settleGuardianReportLock(f.store, lock, fresh.sha256, f.read);
  assert.equal(f.notes.get(path), "Changed again");
  assert.deepEqual(api.readGuardianReportLocks(f.store), []);
  await assert.rejects(api.inspectGuardianReportLock(f.store, lock, f.read));
}
{
  const f = fixture();
  let resume;
  const pending = api.saveGuardianReportToBrain({ ...f, create: async () => {
    await new Promise((resolve) => { resume = resolve; });
    return { path };
  } });
  while (!resume) await new Promise((resolve) => setTimeout(resolve, 1));
  const [lock] = api.readGuardianReportLocks(f.store);
  await assert.rejects(api.inspectGuardianReportLock(f.store, lock, f.read));
  await assert.rejects(api.saveGuardianReportToBrain(f));
  resume();
  await assert.rejects(pending);
  await api.settleGuardianReportLock(f.store, lock, null, f.read);
}
{
  const f = fixture();
  await assert.rejects(api.saveGuardianReportToBrain({ ...f, create: async () => ({ path: "wrong.md" }) }));
  assert.equal(api.readGuardianReportLocks(f.store).length, 1);
  await assert.rejects(api.discardInvalidGuardianReportLocks(f.store));
  const [key] = f.store.data.keys();
  f.store.setItem(key, "{broken");
  assert.throws(() => api.readGuardianReportLocks(f.store));
  await api.discardInvalidGuardianReportLocks(f.store);
  assert.deepEqual(api.readGuardianReportLocks(f.store), []);
}
console.log("Guardian local report handoff and recovery checks passed");
