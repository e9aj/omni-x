import type { AppliedMonitor } from "./workforce-applied-monitor";

export function WorkforceAppliedMonitor({ monitor }: { monitor: NonNullable<AppliedMonitor> }) {
  const m = monitor.matched;
  const show = (value: number | null, suffix = "") => value === null ? "unavailable" : `${value}${suffix}`;
  return <section aria-label="Matched applied revision monitoring">
    <h5>Matched applied revision monitoring</h5>
    {monitor.status === "unverifiable" || !m ? <p>The exact applied definition or saved baseline could not be verified. Reload the proposal and inspect its history.</p> : <>
      <p>Applied revision <code>{monitor.revision}</code>. Matching uses recorded provider/model, specialist tools and requested model. Missing usage, external connections and mixed routes are excluded.</p>
      {m.status === "unavailable" ? <p>The saved baseline changed or could not be verified.</p> :
        <p>{m.matched_per_side} matched task(s) per side · {m.baseline_excluded} baseline and {m.candidate_excluded} applied tasks excluded.</p>}
      {m.status === "matched" && m.baseline && m.candidate && m.deltas ? <>
        <p>Matched sample <code>{m.sample_sha256}</code></p>
        <table><thead><tr><th>Measure</th><th>Baseline</th><th>Applied</th><th>Change</th></tr></thead><tbody>
          <tr><th>Failed / settled</th><td>{m.baseline.failed_tasks}/{m.matched_per_side}</td><td>{m.candidate.failed_tasks}/{m.matched_per_side}</td><td>{show(m.deltas.failure_rate === null ? null : Math.round(m.deltas.failure_rate * 10000) / 100, " percentage points")}</td></tr>
          <tr><th>Owner rating</th><td>{show(m.baseline.average_user_rating)} ({m.baseline.rating_count})</td><td>{show(m.candidate.average_user_rating)} ({m.candidate.rating_count})</td><td>{show(m.deltas.owner_rating)}</td></tr>
          <tr><th>Duration</th><td>{show(m.baseline.average_duration_seconds, " s")}</td><td>{show(m.candidate.average_duration_seconds, " s")}</td><td>{show(m.deltas.duration_seconds, " s")}</td></tr>
          <tr><th>Provider tokens</th><td>{show(m.baseline.average_provider_reported_tokens)}</td><td>{show(m.candidate.average_provider_reported_tokens)}</td><td>{show(m.deltas.provider_tokens)}</td></tr>
        </tbody></table>
      </> : <p>At least three matched tasks per side are required for a comparison.</p>}
      <p className="muted">Task difficulty remains uncontrolled. These observations do not establish causation and do not trigger a rollback or change permissions.</p>
    </>}
  </section>;
}
