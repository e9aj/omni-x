import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseMessagePageSearch, validVisibleConversationQuery, type MessagePageSearch } from "./migration-window-search";

export default function MigrationWindowSearch({ path, id, sha, disabled, onOpen }: {
  path: string; id: string; sha: string; disabled: boolean; onOpen: (offset: number) => void;
}) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<MessagePageSearch>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const request = useRef(0);
  const live = useRef({ path, id, sha, disabled, query });
  live.current = { path, id, sha, disabled, query };
  useEffect(() => {
    request.current++; setResult(undefined); setQuery(""); setBusy(false); setNotice("");
    return () => { request.current++; };
  }, [path, id, sha]);
  async function search(offset = 0) {
    if (disabled || busy || !validVisibleConversationQuery(query)) return;
    const ticket = ++request.current;
    const current = () => ticket === request.current && !live.current.disabled && live.current.path === path &&
      live.current.id === id && live.current.sha === sha && live.current.query === query;
    setBusy(true); setResult(undefined); setNotice("Searching visible messages in the local export…");
    try {
      const raw = await invoke<unknown>("backend_brain_search_message_pages", {
        path, conversationId: id, sourceSha256: sha, query: query.trim(), offset,
      });
      if (!current()) return;
      const checked = parseMessagePageSearch(raw, id, sha, offset);
      setResult(checked); setNotice(`${checked.total} matching message pages. No snippets were returned.`);
    } catch {
      if (current()) setNotice("Search could not be verified. Reinspect the exact export before retrying.");
    } finally { if (ticket === request.current) setBusy(false); }
  }
  return <section className="candidate" aria-label="Find later messages in this conversation">
    <h4>Find messages in this conversation</h4>
    <p className="muted">Search all accessible visible message pages, including those beyond the full-note import limit. Hidden, tool and private reasoning messages are excluded. Opening a page clears current selections.</p>
    <form onSubmit={(event) => { event.preventDefault(); void search(); }}>
      <label>Visible message text<input autoComplete="off" maxLength={80} value={query} disabled={disabled || busy}
        onChange={(event) => { setQuery(event.target.value); setResult(undefined); setNotice(""); }} /></label>
      <button type="submit" disabled={disabled || busy || !validVisibleConversationQuery(query)}>Search this conversation</button>
    </form>
    {notice && <p role="status">{notice}</p>}
    {result && <>
      <ul>{result.pages.map((offset) => <li key={offset}><button type="button" disabled={disabled || busy}
        onClick={() => onOpen(offset)}>Open messages {offset + 1}–{offset + 4}</button></li>)}</ul>
      {result.total > 50 && <div className="migration-pages" role="group" aria-label="Matching message pages">
        <button type="button" disabled={disabled || busy || !result.offset} onClick={() => void search(result.offset - 50)}>Previous matches</button>
        <span>Page matches {result.offset + 1}–{Math.min(result.offset + 50, result.total)} of {result.total}</span>
        <button type="button" disabled={disabled || busy || result.next_offset === null}
          onClick={() => result.next_offset !== null && void search(result.next_offset)}>Next matches</button>
      </div>}
    </>}
  </section>;
}
