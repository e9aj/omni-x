import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseLocalHtmlReview, type LocalHtmlReview as Review } from "./local-html-review";
import LocalHtmlExcerpt from "./LocalHtmlExcerpt";
import { compareLocalHtmlSnapshots } from "./local-html-recheck";
import { reviewLocalHtmlChanges } from "./local-html-change";

function ChangeDetails({ label, change, text = false, context }: {
  label: string; change: ReturnType<typeof reviewLocalHtmlChanges>["text"]; text?: boolean;
  context?: ReturnType<typeof reviewLocalHtmlChanges>["textContext"];
}) {
  if (!change) return <p>{label} · no difference in the displayed review.</p>;
  const display = (items: string[], omitted: number) => text ? <>{change.prefix > 48 && "…"}{context?.preceding}<mark>{items.join("") || "[empty]"}</mark>{omitted > 0 && "…"}{context?.following}{change.suffix > 48 && "…"}</>
    : items.join("\n") || "(none)";
  return <section aria-label={`${label} changes`}>
    <h5>{label}</h5>
    <p className="muted">{change.prefix} unchanged {text ? "code points" : "entries"} before this difference · {change.suffix} after it.</p>
    <p>Previous</p><pre>{display(change.before, change.beforeOmitted)}</pre>
    {change.beforeOmitted > 0 && <p>Further previous content omitted: {change.beforeOmitted}.</p>}
    <p>Updated</p><pre>{display(change.after, change.afterOmitted)}</pre>
    {change.afterOmitted > 0 && <p>Further updated content omitted: {change.afterOmitted}.</p>}
  </section>;
}

export default function LocalHtmlReview({ connected, onStage, studioBusy }: {
  connected: boolean; onStage: (content: string, title: string) => boolean; studioBusy: boolean;
}) {
  const [path, setPath] = useState("");
  const [review, setReview] = useState<Review>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [recheck, setRecheck] = useState<"unchecked" | "unchanged" | "changed" | "failed">("unchecked");
  const [latest, setLatest] = useState<Review>();
  const revision = useRef(0);
  useEffect(() => () => { revision.current++; }, []);
  async function inspect() {
    const selected = path.trim();
    if (!connected || busy || !selected || selected.length > 400 ||
        !/\.html?$/i.test(selected) || /[\u0000-\u001f\u007f]/u.test(selected)) return;
    const current = ++revision.current;
    setBusy(true); setReview(undefined); setLatest(undefined); setRecheck("unchecked"); setMessage("");
    try {
      const result = parseLocalHtmlReview(await invoke<unknown>("backend_browser_local_html_review", { path: selected }));
      if (revision.current === current) { setReview(result); setMessage("Local review ready. No links were opened or forms submitted."); }
    } catch {
      if (revision.current === current) setMessage("Could not review that workspace HTML file. Check its relative path, UTF-8 encoding and 1 MB size limit.");
    } finally { if (revision.current === current) setBusy(false); }
  }
  async function recheckSource() {
    const selected = path.trim();
    if (!connected || busy || !review || !selected) return;
    const current = ++revision.current;
    setBusy(true); setLatest(undefined); setRecheck("failed"); setMessage("");
    try {
      const response = await invoke<unknown>("backend_browser_local_html_review", { path: selected });
      const comparison = compareLocalHtmlSnapshots(review, response);
      if (revision.current !== current) return;
      if (comparison.status === "changed") {
        setLatest(comparison.latest); setRecheck("changed");
        setMessage("The file changed. Review the new snapshot before replacing the displayed review.");
      } else {
        setRecheck("unchanged"); setMessage("The file matched the displayed snapshot at the time of recheck.");
      }
    } catch {
      if (revision.current === current) setMessage("Source recheck failed. The displayed snapshot is retained, and excerpt handoff is paused.");
    } finally { if (revision.current === current) setBusy(false); }
  }
  function clear() {
    revision.current++; setReview(undefined); setLatest(undefined); setRecheck("unchecked"); setBusy(false); setMessage("Local review cleared."); setPath("");
  }
  return <section className="candidate" aria-label="Offline workspace HTML review">
    <h3>Review a local HTML file</h3>
    <p className="muted">Inspect static text, headings, link labels and form control types from one workspace file. No scripts, network requests, link navigation or form submission. Form values and destinations are omitted. CSS visibility is not evaluated.</p>
    <form onSubmit={(event) => { event.preventDefault(); void inspect(); }}>
      <label>Workspace HTML path<input value={path} maxLength={400} disabled={busy} placeholder="relative/path/page.html" onChange={(event) => {
        revision.current++; setPath(event.target.value); setReview(undefined); setLatest(undefined); setRecheck("unchecked"); setMessage("");
      }} /></label>
      <button type="submit" disabled={!connected || busy || !path.trim()}>{busy ? "Reviewing locally…" : "Review local HTML"}</button>
      <button type="button" onClick={clear} disabled={!path && !review && !busy}>Clear local review</button>
    </form>
    {message && <p role="status">{message}</p>}
    {review && <div>
      <p className="muted">Source SHA-256: <code>{review.source_sha256}</code> · {review.source_bytes.toLocaleString()} bytes</p>
      <button type="button" disabled={!connected || busy} onClick={() => void recheckSource()}>Recheck the selected source file</button>
      <p className="muted">Rechecking reads the same workspace file again. A match describes the file at that moment only.</p>
      {latest && <section aria-label="Updated local HTML snapshot">
        <h4>Updated snapshot for review</h4>
        <p>Source SHA-256: <code>{latest.source_sha256}</code> · {latest.source_bytes.toLocaleString()} bytes</p>
        <details open className="candidate"><summary>Compare previous and updated review</summary>
          <p className="muted">These differences cover only the bounded review data. Multiple edits may appear as one span. Form values and destinations are excluded. CSS visibility is not evaluated.</p>
          {(() => {
            const changes = reviewLocalHtmlChanges(review, latest);
            return <>
              <ChangeDetails label="Static text" change={changes.text} context={changes.textContext} text />
              <ChangeDetails label="Outline" change={changes.outline} />
              <ChangeDetails label="Form structure" change={changes.forms} />
              {changes.limitsChanged && <p role="status">One or more review truncation limits changed.</p>}
            </>;
          })()}
        </details>
        {latest.text_limited && <p>Text is limited to the first 20,000 characters.</p>}
        <pre>{latest.text || "No text outside forms was found."}</pre>
        <details><summary>Updated outline and form structure</summary>
          <pre>{JSON.stringify({ outline: latest.outline, outline_limited: latest.outline_limited,
            forms: latest.forms, forms_limited: latest.forms_limited }, null, 2)}</pre>
        </details>
        <button type="button" disabled={busy} onClick={() => {
          setReview(latest); setLatest(undefined); setRecheck("unchanged"); setMessage("Updated snapshot adopted. Select a new passage to prepare a draft.");
        }}>Use reviewed updated snapshot</button>
      </section>}
      <h4>Static text</h4>{review.text_limited && <p>Text is limited to the first 20,000 characters.</p>}
      <pre>{review.text || "No text outside forms was found."}</pre>
      {review.text && <LocalHtmlExcerpt key={review.source_sha256} source={review}
        disabled={studioBusy || busy || recheck === "changed" || recheck === "failed"} onStage={onStage} />}
      <h4>Document outline</h4>{review.outline_limited && <p>Outline limited to 100 labels.</p>}
      {review.outline.length ? <ul>{review.outline.map((item, index) => <li key={index}>{item.type === "heading" ? `Heading ${item.level}` : "Link label"} · {item.label}</li>)}</ul> : <p>No headings or link labels found.</p>}
      <h4>Form structure</h4>{review.forms_limited && <p>Form structure is limited to 250 controls and 50 forms.</p>}
      {review.forms.length ? <ol>{review.forms.map((form, index) => <li key={index}>Form {index + 1}
        <ul>{form.controls.map((control, i) => <li key={i}>{control.type}{control.required ? " · required" : ""}{control.disabled ? " · disabled" : ""}</li>)}</ul>
      </li>)}</ol> : <p>No forms found.</p>}
    </div>}
  </section>;
}
