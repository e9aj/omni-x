import { comparisonCoverage } from "./workforce-comparison-coverage";

export function WorkforceComparisonCoverage({ matched, left, right }: {
  matched: { baseline_excluded: number; candidate_excluded: number }; left: string; right: string;
}) {
  const coverage = comparisonCoverage((matched as { coverage?: unknown }).coverage, matched.baseline_excluded, matched.candidate_excluded);
  if (!coverage) return null;
  return <details><summary>Why tasks were excluded</summary>
    <p className="muted">Counts describe the current comparison. Unusable metadata includes missing usage or unverified assignments. No matching scope means the other revision lacks an eligible observation with the same recorded scope. Surplus means a shared scope has unequal counts.</p>
    <ul>{([['left', left], ['right', right]] as const).map(([side, label]) => <li key={side}>
      {label} · {coverage[side].unusable_metadata} unusable metadata · {coverage[side].no_matching_scope} no matching scope · {coverage[side].surplus_in_scope} surplus in shared scope
    </li>)}</ul>
  </details>;
}
