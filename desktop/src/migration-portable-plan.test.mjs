import assert from "node:assert/strict";
import test from "node:test";
import { decodeMigrationPortablePlan, encodeMigrationPortablePlan, MIGRATION_PORTABLE_PLAN_MAX_BYTES }
  from "./migration-portable-plan.ts";

const plan = { version: 1, source_sha256: "a".repeat(64), folder: "imports/selected", positions: [0, 199, 200] };
const bytes = (text) => new TextEncoder().encode(text);

test("portable plans round-trip only bounded selection metadata", async () => {
  const text = await encodeMigrationPortablePlan(plan);
  assert.deepEqual(await decodeMigrationPortablePlan(bytes(text)), plan);
  assert.deepEqual(Object.keys(JSON.parse(text)).sort(), ["format", "plan", "sha256", "version"]);
  assert.deepEqual(Object.keys(JSON.parse(text).plan).sort(), ["folder", "positions", "source_sha256", "version"]);
});

test("tampering, extra fields, invalid positions and oversized input fail closed", async () => {
  const envelope = JSON.parse(await encodeMigrationPortablePlan(plan));
  await assert.rejects(decodeMigrationPortablePlan(bytes(JSON.stringify({ ...envelope, plan: { ...plan, folder: "different" } }))));
  await assert.rejects(decodeMigrationPortablePlan(bytes(JSON.stringify({ ...envelope, extra: true }))));
  await assert.rejects(decodeMigrationPortablePlan(bytes(JSON.stringify({ ...envelope, plan: { ...plan, text: "private" } }))));
  await assert.rejects(encodeMigrationPortablePlan({ ...plan, positions: [1, 1] }));
  await assert.rejects(encodeMigrationPortablePlan({ ...plan, folder: "../outside" }));
  await assert.rejects(decodeMigrationPortablePlan(new Uint8Array(MIGRATION_PORTABLE_PLAN_MAX_BYTES + 1)));
  await assert.rejects(decodeMigrationPortablePlan(new Uint8Array([0xff])));
});
