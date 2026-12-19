import { compareLocalDiagnostics, type LocalDiagnostics } from "./diagnostics-comparison";

export default function DiagnosticsComparison({ previous, current, onClear, onReviewQueue, onReviewGoals }: {
  previous: LocalDiagnostics;
  current: LocalDiagnostics;
  onClear: () => void;
  onReviewQueue: () => void;
  onReviewGoals: () => void;
}) {
  const comparison = compareLocalDiagnostics(previous, current);
  return <section className="candidate" aria-label="Compare local diagnostic captures">
    <h4>Since the previous check</h4>
    <p className="muted">{new Date(comparison.earlier_at * 1000).toLocaleString()} → {new Date(comparison.later_at * 1000).toLocaleString()}{comparison.version_changed ? " · runtime version changed" : ""}</p>
    <p>Database quick check: {comparison.database_before} → {comparison.database_after}</p>
    <dl>{comparison.counts.map((item) => <div key={item.key}>
      <dt>{{ queued_jobs: "Queued jobs", running_jobs: "Running jobs", active_goals: "Active goals", queue_items_needing_review: "Queued messages needing review" }[item.key]}</dt>
      <dd>{item.earlier} → {item.later} ({item.change > 0 ? "+" : ""}{item.change})</dd>
    </div>)}</dl>
    <p className="muted">These are two local count snapshots. A change does not prove that work completed, failed or improved.</p>
    {current.queue_items_needing_review > 0 && <button type="button" onClick={onReviewQueue}>Review queued messages</button>}
    {current.active_goals > 0 && <button type="button" onClick={onReviewGoals}>Review active goals</button>}
    <button type="button" onClick={onClear}>Clear comparison</button>
  </section>;
}
