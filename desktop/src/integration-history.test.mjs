import assert from "node:assert/strict";
import test from "node:test";
import { requireIntegrationHistory } from "./integration-history.ts";

const event = (id) => ({ id: String(id), event: "enabled", created: 1700000000 });
const page = { name: "fixture", events: [event(4), event(2)], next_before: null };

test("history validates scope, cursor and descending exact IDs", () => {
  assert.deepEqual(requireIntegrationHistory(page, "fixture", "5"), page);
  for (const [value, name, before] of [
    [page, "other", null], [page, "fixture", "4"],
    [{ ...page, events: [event(2), event(4)] }, "fixture", null],
    [{ ...page, events: [event(2), event(2)] }, "fixture", null],
    [{ ...page, events: [{ ...event(2), event: "unknown" }] }, "fixture", null],
    [{ ...page, next_before: "2" }, "fixture", null],
    [{ ...page, events: [{ ...event(2), created: NaN }] }, "fixture", null],
  ]) assert.throws(() => requireIntegrationHistory(value, name, before));
});

test("history cursor remains exact beyond JavaScript safe integers", () => {
  const events = Array.from({ length: 25 }, (_, index) => event(9007199254741020n - BigInt(index)));
  const value = { name: "fixture", events, next_before: events[24].id };
  assert.equal(requireIntegrationHistory(value, "fixture", "9007199254741021").next_before, events[24].id);
});
