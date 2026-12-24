import { useEffect, useState } from "react";
import { previewScreenTextExcerpt, screenExcerptLines, screenTextExcerptMatches, type ScreenTextExcerpt } from "./screen-text-excerpt";
import ScreenTextPassages from "./ScreenTextPassages";
import ScreenMultiRedaction from "./ScreenMultiRedaction";

export default function ScreenTextExcerpt({ source, disabled, onApply }: {
  source: string; disabled: boolean; onApply: (text: string) => void;
}) {
  const [selection, setSelection] = useState<{ source: string; indices: number[] }>({ source: "", indices: [] });
  const [preview, setPreview] = useState<ScreenTextExcerpt | null>(null);
  const [message, setMessage] = useState("");
  // Drop references to previous private text even when the new source is empty.
  useEffect(() => {
    setSelection({ source: "", indices: [] }); setPreview(null); setMessage("");
  }, [source]);
  let lines: string[] | null;
  try { lines = screenExcerptLines(source); }
  catch { lines = null; }
  if (!source.trim()) return null;
  const indices = selection.source === source ? selection.indices : [];
  const current = preview && screenTextExcerptMatches(preview, source, indices) ? preview : null;
  function choose(index: number, checked: boolean) {
    setSelection({ source, indices: checked ? [...indices, index] : indices.filter((item) => item !== index) });
    setPreview(null); setMessage("");
  }
  function prepare() {
    try { setPreview(previewScreenTextExcerpt(source, indices)); setMessage(""); }
    catch (error) { setPreview(null); setMessage(error instanceof Error ? error.message : "Could not prepare the excerpt."); }
  }
  function apply() {
    if (disabled || !current || !screenTextExcerptMatches(current, source, indices)) return;
    onApply(current.text);
    setSelection({ source: current.text, indices: [] }); setPreview(null);
    setMessage("Excerpt applied to the text review. The image and saved copies remain unchanged.");
  }
  return <><details className="candidate">
    <summary>Select a smaller text excerpt</summary>
    <p className="muted">Choose only the lines to keep in the text review before using Chat, Brain or Studio. The image and any earlier copies remain unchanged.</p>
    {!lines ? <p className="muted">This review exceeds the 200-line limit for whole-line selection. Use precise passages below.</p> : <fieldset disabled={disabled}>
      <legend>Lines to retain</legend>
      {lines.map((line, index) => <label key={index}><input type="checkbox" checked={indices.includes(index)} onChange={(event) => choose(index, event.target.checked)} /> Line {index + 1} · {line || "(empty line)"}</label>)}
      <button type="button" disabled={!indices.length} onClick={prepare}>Preview selected text</button>
      {current && <><label>Exact proposed text<textarea className="document-preview" readOnly value={current.text} /></label>
        <button type="button" onClick={apply}>Apply reviewed excerpt</button>
        <button type="button" onClick={() => setPreview(null)}>Discard excerpt preview</button></>}
    </fieldset>}
    {message && <p role="status">{message}</p>}
  </details><ScreenTextPassages source={source} disabled={disabled} onApply={onApply} />
    <ScreenMultiRedaction source={source} disabled={disabled} onApply={onApply} /></>;
}
