import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseVisibleConversationSearch, validVisibleConversationQuery, type VisibleConversationSearch } from "./migration-visible-search";

export default function MigrationVisibleSearch({ path, source, disabled, onOpen }: {
  path: string; source: string; disabled: boolean; onOpen: (offset: number, id: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<VisibleConversationSearch>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function search(offset = 0) {
    if (disabled || busy || !validVisibleConversationQuery(query)) return;
    setBusy(true); setResult(undefined); setNotice("Searching eligible text in the exact local export…");
    try {
      const response = await invoke<unknown>("backend_brain_search_visible_conversations", {
        path, sourceSha256: source, query: query.trim(), offset,
      });
      const parsed = parseVisibleConversationSearch(response, source, offset);
      setResult(parsed); setNotice(`${parsed.total} matching conversations. No text snippets were returned.`);
    } catch {
      setNotice("Search could not be verified. Reinspect the exact export before retrying.");
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Search eligible conversation text">
    <h4>Find by conversation text</h4>
    <p className="muted">Search only visible user and assistant text eligible for the bounded import. Hidden, tool and private reasoning messages are excluded. The search stays local and returns positions without snippets.</p>
    <form onSubmit={(event) => { event.preventDefault(); void search(); }}>
      <label>Text to find<input autoComplete="off" aria-label="Search eligible conversation text" maxLength={80}
        value={query} disabled={disabled || busy} onChange={(event) => { setQuery(event.target.value); setResult(undefined); setNotice(""); }} /></label>
      <button type="submit" disabled={disabled || busy || !validVisibleConversationQuery(query)}>{busy ? "Searching locally…" : "Search eligible text"}</button>
    </form>
    {notice && <p role="status">{notice}</p>}
    {result && <>
      <ul>{result.matches.map((item) => <li key={item.id}>
        <button type="button" disabled={disabled || busy} onClick={() => onOpen(item.page_offset, item.id)}>
          Open export position {Number(item.id.match(/@(\d+)$/)?.[1]) + 1}
        </button> · {item.message_count} messages{item.import_truncated ? " · import truncated" : ""}
      </li>)}</ul>
      {result.total > 50 && <div className="migration-pages" role="group" aria-label="Text search result pages">
        <button type="button" disabled={disabled || busy || result.offset === 0} onClick={() => void search(result.offset - 50)}>Previous matches</button>
        <span>Matches {result.offset + 1}–{Math.min(result.offset + 50, result.total)} of {result.total}</span>
        <button type="button" disabled={disabled || busy || result.next_offset === null} onClick={() => void search(result.next_offset!)}>Next matches</button>
      </div>}
    </>}
  </section>;
}
