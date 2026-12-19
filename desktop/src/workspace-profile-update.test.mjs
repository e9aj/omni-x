import assert from "node:assert/strict";
import test from "node:test";
import { confirmWorkspaceUpdate, reviewWorkspaceUpdate } from "./workspace-profile-update.ts";
import { WORKSPACE_PROFILES_KEY } from "./workspace-profile-persistence.ts";

const appearance = { theme: "dark", density: "comfortable", fontSize: 14, sidebarWidth: 296,
  contextWidth: 428, contextVisible: true, reducedMotion: false, accent: "white" };
const current = { appearance: { ...appearance, theme: "light" }, sidebarCollapsed: true, communication: "concise", reasoning: "high" };
const saved = { id: "one", name: "Local", appearance, sidebarCollapsed: false, communication: "balanced", reasoning: "standard",
  provider: "private-provider", model: "private-model", mode: "FREE", workforceId: "private-team", brainNotePath: "private.md", extra: { keep: true } };
function storage(items = [saved, { ...saved, id: "two", name: "Other" }]) {
  const values = new Map([[WORKSPACE_PROFILES_KEY, JSON.stringify(items)]]);
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

test("review and confirmation update only allowlisted preferences", () => {
  const db = storage();
  const review = reviewWorkspaceUpdate(db, "one", current);
  assert.deepEqual(review.changes.map((item) => item.label), ["Theme", "Sidebar collapsed", "Communication", "Reasoning"]);
  confirmWorkspaceUpdate(db, review, current);
  const [updated, other] = JSON.parse(db.getItem(WORKSPACE_PROFILES_KEY));
  assert.deepEqual(updated, { ...saved, ...current });
  assert.deepEqual(other, { ...saved, id: "two", name: "Other" });
});

test("stale profiles or changed current preferences cannot overwrite saved data", () => {
  const db = storage();
  const review = reviewWorkspaceUpdate(db, "one", current);
  const original = db.getItem(WORKSPACE_PROFILES_KEY);
  assert.throws(() => confirmWorkspaceUpdate(db, review, { ...current, reasoning: "low" }));
  assert.equal(db.getItem(WORKSPACE_PROFILES_KEY), original);
  db.setItem(WORKSPACE_PROFILES_KEY, JSON.stringify([saved]));
  const changed = db.getItem(WORKSPACE_PROFILES_KEY);
  assert.throws(() => confirmWorkspaceUpdate(db, review, current));
  assert.equal(db.getItem(WORKSPACE_PROFILES_KEY), changed);
});

test("invalid, duplicate and unchanged profiles fail closed", () => {
  assert.throws(() => reviewWorkspaceUpdate(storage([saved, saved]), "one", current));
  assert.throws(() => reviewWorkspaceUpdate(storage(), "missing", current));
  assert.throws(() => reviewWorkspaceUpdate(storage(), "one", { ...current, appearance: { ...appearance, fontSize: 99 } }));
  const db = storage();
  const same = { appearance, sidebarCollapsed: false, communication: "balanced", reasoning: "standard" };
  const review = reviewWorkspaceUpdate(db, "one", same);
  assert.equal(review.changes.length, 0);
  assert.throws(() => confirmWorkspaceUpdate(db, review, same));
});

test("failed persistence retains the previous profile snapshot", () => {
  const db = storage();
  const original = db.getItem(WORKSPACE_PROFILES_KEY);
  const review = reviewWorkspaceUpdate(db, "one", current);
  const write = db.setItem;
  let first = true;
  db.setItem = (key, value) => {
    if (first) { first = false; throw new Error("fixture quota failure"); }
    write(key, value);
  };
  assert.throws(() => confirmWorkspaceUpdate(db, review, current), /not changed/);
  assert.equal(db.getItem(WORKSPACE_PROFILES_KEY), original);
});
