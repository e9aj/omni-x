import { useState } from "react";
import { migrationRecoveryDifferences, migrationDifferencePage } from "./migration-recovery-differences";

export default function MigrationReceiptDifference({ expected, existing }: { expected: string; existing: string }) {
  const [selected, setSelected] = useState(0);
  const [beforePage, setBeforePage] = useState(0);
  const [afterPage, setAfterPage] = useState(0);
  const changes = migrationRecoveryDifferences(expected, existing);
  const change = changes[selected];
  if (!change) return <p>The verified texts have no line differences.</p>;
  const before = migrationDifferencePage(expected, change.originalStart, change.originalEnd, beforePage);
  const after = migrationDifferencePage(existing, change.existingStart, change.existingEnd, afterPage);
  return <section aria-label="Verified receipt differences">
    <p>Local read-only comparison. Text may contain private information. No note is changed.</p>
    <label>Changed range<select value={selected} onChange={event => {
      setSelected(Number(event.target.value)); setBeforePage(0); setAfterPage(0);
    }}>{changes.map((item, index) => <option key={index} value={index}>
      Range {index + 1}{item.coarse ? " · combined" : ""}
    </option>)}</select></label>
    <label>Original export · page {before.page + 1} of {before.pages}<textarea readOnly value={before.text} /></label>
    <button type="button" disabled={!before.page} onClick={() => setBeforePage(beforePage - 1)}>Previous original</button>
    <button type="button" disabled={before.page + 1 >= before.pages} onClick={() => setBeforePage(beforePage + 1)}>Next original</button>
    <label>Saved Brain note · page {after.page + 1} of {after.pages}<textarea readOnly value={after.text} /></label>
    <button type="button" disabled={!after.page} onClick={() => setAfterPage(afterPage - 1)}>Previous saved</button>
    <button type="button" disabled={after.page + 1 >= after.pages} onClick={() => setAfterPage(afterPage + 1)}>Next saved</button>
  </section>;
}
