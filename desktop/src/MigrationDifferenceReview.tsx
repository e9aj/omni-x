import { useEffect, useMemo, useState } from "react";
import { migrationDifferencePage, migrationRecoveryDifferences } from "./migration-recovery-differences";
import { prepareMigrationReconciliation } from "./migration-difference-selection";

function DifferenceTextPages({ text, start, end, label }: { text: string; start: number; end: number; label: string }) {
  const [page, setPage] = useState(0);
  const first = useMemo(() => migrationDifferencePage(text, start, end, 0), [text, start, end]);
  const current = Math.min(page, first.pages - 1);
  const part = current ? migrationDifferencePage(text, start, end, current) : first;
  return <>
    <pre className="document-preview">{part.text || (start === end ? "(no lines)" : "(blank line)")}</pre>
    {part.pages > 1 && <div className="migration-pages" role="group" aria-label={`${label} changed text pages`}>
      <button type="button" disabled={current === 0} onClick={() => setPage(current - 1)}>Previous text</button>
      <span>Text page {current + 1} of {part.pages} · characters {part.start + 1}–{part.end} of {part.characters}</span>
      <button type="button" disabled={current === part.pages - 1} onClick={() => setPage(current + 1)}>Next text</button>
    </div>}
  </>;
}

export default function MigrationDifferenceReview({ original, existing }: { original: string; existing: string }) {
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState<{ original: string; existing: string; indices: string; text: string }>();
  const [consent, setConsent] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => { setPage(0); setSelected([]); setPreview(undefined); setConsent(false); setNotice(""); }, [original, existing]);
  const currentPreview = preview && preview.original === original && preview.existing === existing && preview.indices === JSON.stringify(selected) ? preview : undefined;
  const changes = useMemo(() => migrationRecoveryDifferences(original, existing), [original, existing]);
  const pageSize = 5, last = Math.max(0, Math.ceil(changes.length / pageSize) - 1);
  const current = Math.min(page, last);
  const label = (start: number, end: number) => start === end ? `line boundary ${start + 1}` :
    start + 1 === end ? `line ${end}` : `lines ${start + 1}–${end}`;
  return <details className="candidate">
    <summary>Review line differences</summary>
    <p className="muted">Local literal line comparison. Line-ending changes count as differences. Large differences may be grouped. Page through each changed range to inspect its full text.</p>
    {!changes.length && <p>No line differences found.</p>}
    {changes.slice(current * pageSize, (current + 1) * pageSize).map((change, index) => {
      return <section className="candidate" key={current * pageSize + index}>
        <h6>Change {current * pageSize + index + 1}{change.coarse ? " · grouped comparison" : ""}</h6>
        <label className="checkbox-row"><input type="checkbox" checked={selected.includes(current * pageSize + index)} onChange={event => {
          const n = current * pageSize + index;
          const checked = event.target.checked;
          setSelected(items => checked ? [...items, n] : items.filter(item => item !== n));
          setPreview(undefined); setConsent(false); setNotice("");
        }} /> Use original text for this change in a separate draft</label>
        <p>Original · {label(change.originalStart, change.originalEnd)}</p>
        <DifferenceTextPages text={original} start={change.originalStart} end={change.originalEnd} label="Original" />
        <p>Existing · {label(change.existingStart, change.existingEnd)}</p>
        <DifferenceTextPages text={existing} start={change.existingStart} end={change.existingEnd} label="Existing" />
      </section>;
    })}
    {last > 0 && <div className="migration-pages" role="group" aria-label="Line difference pages">
      <button type="button" disabled={current === 0} onClick={() => setPage(current - 1)}>Previous changes</button>
      <span>Page {current + 1} of {last + 1}</span>
      <button type="button" disabled={current === last} onClick={() => setPage(current + 1)}>Next changes</button>
    </div>}
    {changes.length > 0 && <section aria-label="Reconcile selected changes">
      <p>{selected.length} original ranges selected. The existing Brain note remains unchanged.</p>
      <button type="button" disabled={!selected.length} onClick={() => {
        try { setPreview({ original, existing, indices: JSON.stringify(selected), text: prepareMigrationReconciliation(original, existing, selected) });
          setConsent(false); setNotice("Review the full reconciled draft before copying."); }
        catch { setNotice("The selected changes could not be reconciled."); }
      }}>Preview reconciled draft</button>
      <button type="button" disabled={!selected.length} onClick={() => { setSelected([]); setPreview(undefined); setConsent(false); }}>Clear selected changes</button>
      {currentPreview && <><label>Full reconciled draft<textarea className="document-preview" readOnly value={currentPreview.text} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed the complete draft and authorise copying it to the system clipboard.</label>
        <button type="button" disabled={!consent} onClick={() => { if (!consent || !currentPreview) return;
          setConsent(false);
          if (!navigator.clipboard?.writeText) { setNotice("Clipboard unavailable. Select the draft text to copy it manually."); return; }
          void navigator.clipboard.writeText(currentPreview.text).then(() => setNotice("Reviewed draft copied. No note was changed."))
            .catch(() => setNotice("Clipboard unavailable. Select the draft text to copy it manually."));
        }}>Copy reviewed draft</button>
      </>}
      {notice && <p role="status">{notice}</p>}
    </section>}
  </details>;
}
