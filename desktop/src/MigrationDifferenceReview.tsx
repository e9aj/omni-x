import { useMemo, useState } from "react";
import { migrationDifferenceExcerpt, migrationRecoveryDifferences } from "./migration-recovery-differences";

export default function MigrationDifferenceReview({ original, existing }: { original: string; existing: string }) {
  const [page, setPage] = useState(0);
  const changes = useMemo(() => migrationRecoveryDifferences(original, existing), [original, existing]);
  const pageSize = 5, last = Math.max(0, Math.ceil(changes.length / pageSize) - 1);
  const current = Math.min(page, last);
  const label = (start: number, end: number) => start === end ? `line boundary ${start + 1}` :
    start + 1 === end ? `line ${end}` : `lines ${start + 1}–${end}`;
  return <details className="candidate">
    <summary>Review line differences</summary>
    <p className="muted">Local literal line comparison. Line-ending changes count as differences. Large differences may be grouped. Full verified notes remain available below.</p>
    {!changes.length && <p>No line differences found.</p>}
    {changes.slice(current * pageSize, (current + 1) * pageSize).map((change, index) => {
      const before = migrationDifferenceExcerpt(original, change.originalStart, change.originalEnd);
      const after = migrationDifferenceExcerpt(existing, change.existingStart, change.existingEnd);
      return <section className="candidate" key={current * pageSize + index}>
        <h6>Change {current * pageSize + index + 1}{change.coarse ? " · grouped comparison" : ""}</h6>
        <p>Original · {label(change.originalStart, change.originalEnd)}</p>
        <pre className="document-preview">{before.text || (change.originalStart === change.originalEnd ? "(no lines)" : "(blank line)")}</pre>{before.truncated && <small>Excerpt limited to 4,000 characters. See the full original.</small>}
        <p>Existing · {label(change.existingStart, change.existingEnd)}</p>
        <pre className="document-preview">{after.text || (change.existingStart === change.existingEnd ? "(no lines)" : "(blank line)")}</pre>{after.truncated && <small>Excerpt limited to 4,000 characters. See the full existing note.</small>}
      </section>;
    })}
    {last > 0 && <div className="migration-pages" role="group" aria-label="Line difference pages">
      <button type="button" disabled={current === 0} onClick={() => setPage(current - 1)}>Previous changes</button>
      <span>Page {current + 1} of {last + 1}</span>
      <button type="button" disabled={current === last} onClick={() => setPage(current + 1)}>Next changes</button>
    </div>}
  </details>;
}
