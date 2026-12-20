import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { LINK_REVIEW_STATES, markdownLinkCandidates, markdownLinkReviewDraft, type LinkChoice, type LinkPage, type LinkReviewState } from "./markdown-link-review";

export function MarkdownLinkReview({ path, page, destination, disabled, onStage }: {
  path: string; page: LinkPage; destination: string; disabled: boolean; onStage: (draft: string, title: string) => boolean;
}) {
  const context = JSON.stringify([path, page, destination]);
  const live = useRef({ context, disabled });
  live.current = { context, disabled };
  const generation = useRef(0);
  const [choices, setChoices] = useState<{ context: string; values: LinkChoice[] }>();
  const [preview, setPreview] = useState<{ context: string; text: string }>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    generation.current++; setChoices(undefined); setPreview(undefined); setConfirmed(false); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [context]);
  let inventory: ReturnType<typeof markdownLinkCandidates>;
  try { inventory = markdownLinkCandidates(page); }
  catch { return <p role="alert">This source page cannot be checked for links.</p>; }
  const selected = choices?.context === context ? choices.values : [];
  const draft = preview?.context === context ? preview : undefined;
  function choose(index: number, state: string) {
    const values = selected.filter(item => item.index !== index);
    if (LINK_REVIEW_STATES.includes(state as LinkReviewState)) values.push({ index, state: state as LinkReviewState });
    setChoices({ context, values }); setPreview(undefined); setConfirmed(false); setNotice("");
  }
  function prepare() {
    try {
      const text = markdownLinkReviewDraft(page, destination.trim(), selected);
      setPreview({ context, text }); setConfirmed(false); setNotice("Review the exact checklist before staging.");
    } catch { setPreview(undefined); setNotice("Choose a valid new Brain destination and at least one link outcome."); }
  }
  async function stage() {
    if (disabled || busy || !draft || !confirmed) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && live.current.context === context && !live.current.disabled;
    setBusy(true); setNotice("Rechecking the displayed source page locally…");
    try {
      const fresh = await invoke<LinkPage>("backend_brain_inspect_markdown_page", {
        path, offset: page.offset, sourceSha256: page.source_sha256,
      });
      if (!current()) return;
      if (fresh.source_sha256 !== page.source_sha256 || fresh.offset !== page.offset ||
          fresh.next_offset !== page.next_offset || fresh.preview !== page.preview ||
          markdownLinkReviewDraft(fresh, destination.trim(), selected) !== draft.text) throw new Error("Source changed.");
      if (onStage(draft.text, "Markdown link review")) setNotice("Opened the reviewed checklist as an unsaved Studio draft.");
      else setNotice("Studio staging cancelled. The existing draft was preserved.");
    } catch {
      if (current()) { setPreview(undefined); setConfirmed(false); setNotice("The source could not be verified. Inspect the Markdown file again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Review relative links on this source page</summary>
    <p>Moving a note can change relative links. Review simple inline links and images against the intended Brain destination. This local check never opens targets or rewrites the source. Code examples may appear; reference links, wiki links, URLs and incomplete boundary lines are excluded.</p>
    <p>Source page {page.offset / 8000 + 1} · {inventory.candidates.length} candidates{inventory.omitted ? ` · ${inventory.omitted} over the 40-item limit` : ""}. Review only entries relevant to the intended import.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Owner review</legend>
      {inventory.candidates.map((item, index) => <label key={index}>Line {item.line}, column {item.column} · {item.kind} · {item.target}
        <select value={selected.find(choice => choice.index === index)?.state ?? ""} onChange={event => choose(index, event.target.value)}>
          <option value="">Not reviewed</option>
          {LINK_REVIEW_STATES.map(state => <option key={state} value={state}>{state === "keep" ? "Keep as is" : state === "update" ? "Needs updating" : "Unresolved"}</option>)}
        </select>
      </label>)}
      <button type="button" disabled={!selected.length || !destination.trim()} onClick={prepare}>Preview link checklist</button>
      {draft && <>
        <label>Exact unsaved checklist<textarea className="document-preview" readOnly value={draft.text} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed the checklist and destination.</label>
        <button type="button" disabled={!confirmed} onClick={() => void stage()}>Stage checklist in Studio</button>
        <button type="button" onClick={() => { setPreview(undefined); setConfirmed(false); }}>Discard checklist preview</button>
      </>}
    </fieldset>
    <p role="status">{notice}</p>
  </details>;
}
