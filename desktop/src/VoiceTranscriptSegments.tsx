import { useState } from "react";
import type { VoiceTranscriptSegment } from "./voice-transcription-review";
import { findVoiceSegments } from "./voice-segment-search";

function time(seconds: number): string {
  const tenths = Math.floor(seconds * 10);
  return `${Math.floor(tenths / 600).toString().padStart(2, "0")}:${Math.floor(tenths / 10 % 60).toString().padStart(2, "0")}.${tenths % 10}`;
}

export function VoiceTranscriptSegments({ segments, selected, disabled, onSelect }: {
  segments: VoiceTranscriptSegment[]; selected: number[] | null; disabled: boolean; onSelect: (value: number[] | null) => void;
}) {
  const [page, setPage] = useState(0);
  const [query, setQuery] = useState("");
  const matches = findVoiceSegments(segments, query);
  const pageCount = Math.ceil(matches.length / 25);
  const current = Math.max(0, Math.min(page, pageCount - 1));
  const chosen = new Set(selected ?? segments.map((_, index) => index));
  function toggle(index: number, checked: boolean) {
    const next = new Set(chosen);
    if (checked) next.add(index); else next.delete(index);
    onSelect(next.size === segments.length ? null : [...next].sort((a, b) => a - b));
  }
  return <details className="candidate">
    <summary>Review timestamped transcript segments</summary>
    <p>Times are approximate local transcription cues. Select the segments to compare with the editable transcript. Selected text is joined in source order. No audio is played or uploaded.</p>
    <fieldset disabled={disabled}>
      <legend>Transcript segments · {chosen.size} of {segments.length} selected</legend>
      <label>Find in timestamped segments<input type="search" maxLength={200} value={query} onChange={event => { setQuery(event.target.value); setPage(0); }} /></label>
      <p role="status">{matches.length} matching segments. Selection is preserved when filtering.</p>
      <button type="button" onClick={() => onSelect(null)}>Select all segments</button>
      <button type="button" onClick={() => onSelect([])}>Select no segments</button>
      <ol>{matches.slice(current * 25, current * 25 + 25).map(({ segment, index }) => {
        return <li key={index} value={index + 1}><label className="checkbox-row"><input type="checkbox" checked={chosen.has(index)}
          onChange={event => toggle(index, event.target.checked)} />
          <span>{time(segment.start)}–{time(segment.end)} · {segment.text}</span></label></li>;
      })}</ol>
      {pageCount > 1 && <div className="migration-pages">
        <button type="button" disabled={current === 0} onClick={() => setPage(current - 1)}>Previous segments</button>
        <span>Page {current + 1} of {pageCount}</span>
        <button type="button" disabled={current + 1 >= pageCount} onClick={() => setPage(current + 1)}>Next segments</button>
      </div>}
    </fieldset>
  </details>;
}
