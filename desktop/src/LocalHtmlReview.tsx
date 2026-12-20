import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseLocalHtmlReview, type LocalHtmlReview as Review } from "./local-html-review";
import LocalHtmlExcerpt from "./LocalHtmlExcerpt";

export default function LocalHtmlReview({ connected, onStage, studioBusy }: {
  connected: boolean; onStage: (content: string, title: string) => boolean; studioBusy: boolean;
}) {
  const [path, setPath] = useState("");
  const [review, setReview] = useState<Review>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const revision = useRef(0);
  useEffect(() => () => { revision.current++; }, []);
  async function inspect() {
    const selected = path.trim();
    if (!connected || busy || !selected || selected.length > 400 ||
        !/\.html?$/i.test(selected) || /[\u0000-\u001f\u007f]/u.test(selected)) return;
    const current = ++revision.current;
    setBusy(true); setReview(undefined); setMessage("");
    try {
      const result = parseLocalHtmlReview(await invoke<unknown>("backend_browser_local_html_review", { path: selected }));
      if (revision.current === current) { setReview(result); setMessage("Local review ready. No links were opened or forms submitted."); }
    } catch {
      if (revision.current === current) setMessage("Could not review that workspace HTML file. Check its relative path, UTF-8 encoding and 1 MB size limit.");
    } finally { if (revision.current === current) setBusy(false); }
  }
  function clear() {
    revision.current++; setReview(undefined); setBusy(false); setMessage("Local review cleared."); setPath("");
  }
  return <section className="candidate" aria-label="Offline workspace HTML review">
    <h3>Review a local HTML file</h3>
    <p className="muted">Inspect static text, headings, link labels and form control types from one workspace file. No scripts, network requests, link navigation or form submission. Form values and destinations are omitted. CSS visibility is not evaluated.</p>
    <form onSubmit={(event) => { event.preventDefault(); void inspect(); }}>
      <label>Workspace HTML path<input value={path} maxLength={400} disabled={busy} placeholder="relative/path/page.html" onChange={(event) => {
        revision.current++; setPath(event.target.value); setReview(undefined); setMessage("");
      }} /></label>
      <button type="submit" disabled={!connected || busy || !path.trim()}>{busy ? "Reviewing locally…" : "Review local HTML"}</button>
      <button type="button" onClick={clear} disabled={!path && !review && !busy}>Clear local review</button>
    </form>
    {message && <p role="status">{message}</p>}
    {review && <div>
      <p className="muted">Source SHA-256: <code>{review.source_sha256}</code> · {review.source_bytes.toLocaleString()} bytes</p>
      <h4>Static text</h4>{review.text_limited && <p>Text is limited to the first 20,000 characters.</p>}
      <pre>{review.text || "No text outside forms was found."}</pre>
      {review.text && <LocalHtmlExcerpt key={review.source_sha256} source={review} disabled={studioBusy} onStage={onStage} />}
      <h4>Document outline</h4>{review.outline_limited && <p>Outline limited to 100 labels.</p>}
      {review.outline.length ? <ul>{review.outline.map((item, index) => <li key={index}>{item.type === "heading" ? `Heading ${item.level}` : "Link label"} · {item.label}</li>)}</ul> : <p>No headings or link labels found.</p>}
      <h4>Form structure</h4>{review.forms_limited && <p>Form structure is limited to 250 controls and 50 forms.</p>}
      {review.forms.length ? <ol>{review.forms.map((form, index) => <li key={index}>Form {index + 1}
        <ul>{form.controls.map((control, i) => <li key={i}>{control.type}{control.required ? " · required" : ""}{control.disabled ? " · disabled" : ""}</li>)}</ul>
      </li>)}</ol> : <p>No forms found.</p>}
    </div>}
  </section>;
}
