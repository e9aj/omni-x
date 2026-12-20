import { parseSkillPackageDrift } from "./skill-package-drift";

export default function SkillPackageDriftReview({ value, currentDigest }: { value: unknown; currentDigest: string }) {
  const review = parseSkillPackageDrift(value, currentDigest);
  if (!review) return <p role="status">The previous package comparison could not be verified. Review the complete current package.</p>;
  const describe = (entry: NonNullable<typeof review.changes[number]["current"]> | null) => !entry ? "Absent" :
    entry.type === "directory" ? "Directory" : `${entry.size} bytes · mode ${entry.mode.toString(8)} · SHA-256 ${entry.sha256}`;
  return <section className="candidate" aria-label="Changes since last skill approval">
    <h4>Changes since last skill approval</h4>
    {review.status === "unavailable" ? <p>No verifiable previous approval manifest is available.</p> : <>
      <p>Last approved manifest <code>{review.previous_sha256}</code></p>
      <p>Current manifest <code>{review.current_sha256}</code></p>
      {review.status === "unchanged" ? <p>The package matches its last approved manifest.</p> : <>
        <p>{review.changes.length} file or directory change(s). Review the current package before separately requesting enablement.</p>
        <ul>{review.changes.map(change => <li key={change.path}><strong>{change.kind} · {change.path}</strong>
          <div>Previously: {describe(change.previous)}</div><div>Current: {describe(change.current)}</div></li>)}</ul>
      </>}
    </>}
    <p className="muted">This comparison contains manifest metadata only. Earlier file contents are not retained here. No skill state changed.</p>
  </section>;
}
