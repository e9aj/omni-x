type Counts = { unusable_metadata: number; no_matching_scope: number; surplus_in_scope: number };

export function comparisonCoverage(value: unknown, leftExcluded: number, rightExcluded: number): { left: Counts; right: Counts } | null {
  if (!value || typeof value !== "object") return null;
  const c = value as { left?: Counts; right?: Counts };
  function valid(side: Counts | undefined, excluded: number): side is Counts {
    if (!side || typeof side !== "object") return false;
    const counts = [side.unusable_metadata, side.no_matching_scope, side.surplus_in_scope];
    return counts.every(n => Number.isSafeInteger(n) && n >= 0) && counts.reduce((a, b) => a + b, 0) === excluded;
  }
  return valid(c.left, leftExcluded) && valid(c.right, rightExcluded) ? { left: c.left, right: c.right } : null;
}
