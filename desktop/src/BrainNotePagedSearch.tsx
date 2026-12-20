import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Result = { path: string; snippet: string; score: number };
type Page = {
  results: Result[]; offset: number; next_offset: number | null; scanned: number; listed: number;
  skipped: number; listing_limited: boolean; extended: boolean; snapshot: string; writes_performed: false;
};
function validPage(page: Page, offset: number, extended: boolean): boolean {
  return !!page && page.offset === offset && page.writes_performed === false &&
    page.extended === extended &&
    typeof page.snapshot === "string" && /^[a-f0-9]{64}$/.test(page.snapshot) &&
    Number.isSafeInteger(page.listed) && page.listed >= 0 && page.listed <= (extended ? 10_000 : 1000) &&
    Number.isSafeInteger(page.scanned) && page.scanned >= 0 && page.scanned <= 100 &&
    offset + page.scanned <= page.listed && Number.isSafeInteger(page.skipped) &&
    page.skipped >= 0 && page.skipped <= page.scanned && typeof page.listing_limited === "boolean" &&
    (page.next_offset === null ? offset + page.scanned === page.listed :
      page.scanned > 0 && page.next_offset === offset + page.scanned && page.next_offset < page.listed) &&
    Array.isArray(page.results) && page.results.length <= 20 && page.results.length <= page.scanned &&
    page.results.every(item => !!item && typeof item.path === "string" && item.path.length > 0 && item.path.length <= 400 &&
      !/[\\:\u0000-\u001f\u007f]/u.test(item.path) && !item.path.split("/").some(part => !part || part === "." || part === "..") &&
      item.path.toLowerCase().endsWith(".md") && typeof item.snippet === "string" && item.snippet.length <= 300 &&
      Number.isSafeInteger(item.score) && item.score >= 1 && item.score <= 40);
}

export default function BrainNotePagedSearch({ connected, onOpen }: { connected: boolean; onOpen: (path: string) => void }) {
  const [query, setQuery] = useState("");
  const [extended, setExtended] = useState(false);
  const [page, setPage] = useState<Page>();
  const [previous, setPrevious] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const lock = useRef(false);
  async function search(offset = 0, direction: "start" | "next" | "previous" = "start") {
    const text = query.trim();
    if (!connected || lock.current || !text || text.length > 200 || (direction !== "start" && !page)) return;
    const ticket = ++generation.current;
    lock.current = true; setBusy(true); setNotice("");
    if (direction === "start") { setPage(undefined); setPrevious([]); }
    try {
      const response = await invoke<Page>("backend_brain_note_search_page", {
        query: text, offset, extended, ...(direction !== "start" && page ? { snapshot: page.snapshot } : {}),
      });
      if (ticket !== generation.current) return;
      if (!validPage(response, offset, extended) || (direction !== "start" && response.snapshot !== page?.snapshot)) throw new Error();
      setPage(response);
      if (direction === "next") setPrevious(items => [...items, page!.offset]);
      if (direction === "previous") setPrevious(items => items.slice(0, -1));
      setNotice("Local note page searched. Results are ranked within this page.");
    } catch {
      if (ticket === generation.current) {
        setPage(undefined); setPrevious([]);
        setNotice("Search could not be completed or the note listing changed. Start a new search.");
      }
    } finally { lock.current = false; setBusy(false); }
  }
  return <details className="candidate">
    <summary>Search further through Brain notes</summary>
    <p>Search successive ranges of the current note listing, up to 1,000 notes by default. Each page scans at most 100 notes or 10 MB and shows up to 20 matches. Matching uses note paths and the first 200,000 characters of each note. The listing is checked again between pages. Note contents may change during the search.</p>
    <form onSubmit={event => { event.preventDefault(); void search(); }}>
      <label>Brain note search<input value={query} maxLength={200} disabled={busy} onChange={event => {
        generation.current++; setQuery(event.target.value); setPage(undefined); setPrevious([]); setNotice("");
      }} /></label>
      <label><input type="checkbox" checked={extended} disabled={busy} onChange={event => {
        generation.current++; setExtended(event.target.checked); setPage(undefined); setPrevious([]); setNotice("");
      }} /> Search the extended vault listing</label>
      {extended && <p>Extended search lists up to 10,000 notes, 20,000 entries and 512 directories, to a depth of 12. Redirected files and history are excluded. Listing limits or inaccessible directories can leave notes unlisted.</p>}
      <button type="submit" disabled={!connected || busy || !query.trim()}>Start note search</button>
    </form>
    {page && <>
      <p>{page.listed ? `Scanned ${page.scanned} notes from position ${page.offset + 1} of ${page.listed}.` : "No notes listed."} {page.skipped} unreadable notes skipped on this page.
        {page.listing_limited && (extended ? " The extended listing may be incomplete." : " The listing reached its 1,000-note limit.")}</p>
      {page.results.length ? <ul>{page.results.map(item => <li key={item.path}>
        <button type="button" disabled={!connected || busy} onClick={() => onOpen(item.path)}>{item.path}</button>
        <small>{item.snippet}</small>
      </li>)}</ul> : <p>No matches in this range.</p>}
      <button type="button" disabled={!connected || busy || !previous.length}
        onClick={() => void search(previous.at(-1)!, "previous")}>Previous range</button>
      <button type="button" disabled={!connected || busy || page.next_offset === null}
        onClick={() => void search(page.next_offset!, "next")}>Search next range</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
