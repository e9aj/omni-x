import { useEffect, useState } from "react";
import MigrationSourcePicker from "./MigrationSourcePicker";
import { addMarkdownSource, recordMarkdownImport, type MarkdownWorklistItem, type VerifiedMarkdownImport } from "./migration-markdown-worklist";

export default function MarkdownSourceWorklist({ currentPath, verified, disabled, onOpen }: {
  currentPath: string; verified?: VerifiedMarkdownImport; disabled: boolean; onOpen: (path: string) => void;
}) {
  const [items, setItems] = useState<MarkdownWorklistItem[]>([]);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    if (verified) setItems(previous => recordMarkdownImport(previous, verified));
  }, [verified]);
  function add(path: string) {
    const updated = addMarkdownSource(items, path);
    if (updated === items) { setNotice("That source is already listed or the ten-source limit has been reached."); return; }
    setItems(updated); setNotice("Source added to this window’s worklist. Open it to inspect and import separately.");
  }
  return <details className="candidate">
    <summary>Work through multiple Markdown sources</summary>
    <p>Add up to ten workspace files and review each using the existing import controls. Each import requires its own confirmation and exact readback. This worklist is kept only in this view and does not import automatically.</p>
    <MigrationSourcePicker kind="markdown" disabled={disabled || items.length >= 10} onSelect={add} />
    {!!items.length && <ol>{items.map(item => <li key={item.path}>
      <p>{item.path}{currentPath.trim() === item.path ? " · current source" : ""}</p>
      {item.verified && <p>Verified at import · {item.verified.scope === "full" ? "complete file" : "selected pages"} · {item.verified.destination}
        {" · source SHA-256 "}<code>{item.verified.sourceSha256}</code></p>}
      <button type="button" disabled={disabled || currentPath.trim() === item.path} onClick={() => onOpen(item.path)}>Open for review</button>
      <button type="button" disabled={disabled} onClick={() => { setItems(previous => previous.filter(entry => entry.path !== item.path)); setNotice("Source removed from the worklist. Saved notes are unchanged."); }}>Remove from worklist</button>
    </li>)}</ol>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
