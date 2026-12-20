import type { FindingHistoryPage } from "./guardian-finding-history";
import { requireRetestInspection, type RetestInspection } from "./guardian-retest-inspection";

type Event = FindingHistoryPage["events"][number];
type Identity = { assessmentId: string; findingId: string; updated: number };

export function retestChoices(events: Event[]): Event[] {
  return events.filter((event) => event.kind === "finding_retest_recorded" && !!event.outcome);
}

export function compareRetests(firstRaw: unknown, secondRaw: unknown, identity: Identity, first: Event, second: Event) {
  if (first.kind !== "finding_retest_recorded" || second.kind !== "finding_retest_recorded" ||
      !first.outcome || !second.outcome || first.id >= second.id) {
    throw new Error("Choose two retests in chronological order.");
  }
  const baseline = requireRetestInspection(firstRaw, { ...identity, eventId: first.id, outcome: first.outcome });
  const current = requireRetestInspection(secondRaw, { ...identity, eventId: second.id, outcome: second.outcome });
  if (baseline.created !== first.created || current.created !== second.created ||
      baseline.expected_plan_updated > baseline.created || current.expected_plan_updated > current.created) {
    throw new Error("The saved retest history changed or is invalid.");
  }
  return {
    baseline, current,
    samePlan: baseline.expected_plan_updated === current.expected_plan_updated,
    sameMethod: baseline.method === current.method,
    sameReference: baseline.reference === current.reference,
  };
}

export type RetestComparison = {
  baseline: RetestInspection; current: RetestInspection;
  samePlan: boolean; sameMethod: boolean; sameReference: boolean;
};
