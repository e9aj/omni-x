import { useEffect, useRef, useState, type PointerEvent } from "react";
import type { PixelCrop } from "./screen-crop";
import { inspectScreenPngStructure, SCREEN_PNG_READBACK_LIMIT } from "./screen-png-readback";
import ScreenPngRegionReceiptReview from "./ScreenPngRegionReceiptReview";
import ScreenPngPreciseRedaction from "./ScreenPngPreciseRedaction";
import { parseScreenPixelFields, checkedScreenPixelRegions, checkScreenPngRegions, screenRegionFromDisplay,
  type ScreenRegionPixelResult } from "./screen-png-region-check";

type Source = { blob: Blob; url: string; width: number; height: number; kind: "prepared" | "file" };
type Fields = Record<keyof PixelCrop, string>;
const initial: Fields = { left: "0", top: "0", width: "1", height: "1" };
const fieldsOf = (region: PixelCrop): Fields => ({ left: String(region.left), top: String(region.top),
  width: String(region.width), height: String(region.height) });


export default function ScreenPngRegionReview({ reference, disabled }: { reference: Blob | null; disabled: boolean }) {
  const [source, setSource] = useState<Source>();
  const [fields, setFields] = useState<Fields>(initial);
  const [regions, setRegions] = useState<PixelCrop[]>([]);
  const [results, setResults] = useState<ScreenRegionPixelResult[]>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const drag = useRef<{ pointer: number; x: number; y: number } | null>(null);
  const latest = useRef({ reference, disabled, source });
  latest.current = { reference, disabled, source };
  const current = source && (source.kind === "file" || source.blob === reference) ? source : undefined;
  useEffect(() => {
    generation.current++; setBusy(false);
    setSource(previous => previous?.kind === "prepared" && previous.blob !== reference ? undefined : previous);
    setRegions([]); setResults(undefined); setFields(initial); setNotice(""); drag.current = null;
    return () => { generation.current++; };
  }, [reference]);
  useEffect(() => () => { if (source) URL.revokeObjectURL(source.url); }, [source]);

  async function load(blob: Blob | undefined, kind: Source["kind"], restored?: PixelCrop[]): Promise<boolean> {
    if (!blob || disabled || busy) return false;
    const ticket = ++generation.current;
    setBusy(true); setNotice("");
    try {
      if (!blob.size || blob.size > SCREEN_PNG_READBACK_LIMIT) throw new Error("Choose a PNG of 12 MB or less.");
      const dimensions = inspectScreenPngStructure(new Uint8Array(await blob.arrayBuffer()));
      if (ticket !== generation.current || latest.current.disabled || (kind === "prepared" && latest.current.reference !== blob)) return false;
      const nextRegions = restored ? checkedScreenPixelRegions(restored, dimensions.width, dimensions.height) : [];
      setSource({ blob, url: URL.createObjectURL(blob), ...dimensions, kind });
      setRegions(nextRegions); setResults(undefined); setFields(initial); drag.current = null;
      setNotice(restored ? "Verified region bounds opened. Check the pixels again to review them." : "Select the regions you expect to be opaque black.");
      return true;
    } catch {
      if (ticket === generation.current) setNotice("The PNG could not be opened. The existing region selection was preserved.");
      return false;
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function add() {
    if (!current || disabled || busy) return;
    try {
      const next = checkedScreenPixelRegions([...regions, parseScreenPixelFields(fields)], current.width, current.height);
      setRegions(next); setResults(undefined); setNotice("");
    } catch (error) { setNotice(error instanceof Error ? error.message : "Invalid region."); }
  }
  function pointer(event: PointerEvent<HTMLImageElement>, phase: "start" | "end") {
    if (!current || disabled || busy) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - bounds.left, y = event.clientY - bounds.top;
    if (phase === "start") {
      drag.current = { pointer: event.pointerId, x, y };
      event.currentTarget.setPointerCapture(event.pointerId);
    } else {
      const start = drag.current; drag.current = null;
      if (!start || start.pointer !== event.pointerId) return;
      const selected = screenRegionFromDisplay(start.x, start.y, x, y, bounds.width, bounds.height, current.width, current.height);
      if (selected) { setFields(fieldsOf(selected)); setResults(undefined); setNotice("Review the pixel bounds before adding the region."); }
    }
  }
  async function check() {
    if (!current || disabled || busy || !regions.length) return;
    const ticket = ++generation.current, expected = current;
    setBusy(true); setResults(undefined); setNotice("Checking selected pixels locally…");
    try {
      const result = await checkScreenPngRegions(expected.blob, regions);
      if (ticket !== generation.current || latest.current.disabled || latest.current.source !== expected ||
          (expected.kind === "prepared" && latest.current.reference !== expected.blob)) return;
      setResults(result.regions); setNotice("Pixel check finished. Black pixels alone do not establish that private information was removed.");
    } catch {
      if (ticket === generation.current) setNotice("The PNG pixels could not be checked locally.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  let outline: PixelCrop | undefined;
  if (current) {
    try { outline = checkedScreenPixelRegions([parseScreenPixelFields(fields)], current.width, current.height)[0]; } catch { /* Editable bounds. */ }
  }
  return <details className="candidate">
    <summary>Check opaque black pixels in selected PNG regions</summary>
    <p className="muted">Choose a prepared or saved PNG and mark the areas you expect to be black. This checks exact RGBA pixels in those areas only. It cannot identify private details or prove that the right areas were covered. Files remain local.</p>
    <fieldset disabled={disabled || busy}><legend>Local pixel verification</legend>
      {reference && <button type="button" onClick={() => void load(reference, "prepared")}>Use prepared PNG</button>}
      <label>Choose saved PNG<input type="file" accept=".png,image/png" onChange={event => {
        const file = event.target.files?.[0]; event.target.value = ""; void load(file, "file");
      }} /></label>
      {current && <>
        <p>{current.width} × {current.height} pixels · {current.kind === "prepared" ? "prepared preview" : "selected file"}</p>
        <div className="screen-crop-image">
          <img className="clipboard-image-preview" src={current.url} alt="PNG for local region verification" draggable={false}
            onPointerDown={event => pointer(event, "start")} onPointerUp={event => pointer(event, "end")}
            onPointerCancel={() => { drag.current = null; }} />
          {outline && <span className="screen-crop-outline" aria-hidden="true" style={{
            left: `${outline.left / current.width * 100}%`, top: `${outline.top / current.height * 100}%`,
            width: `${outline.width / current.width * 100}%`, height: `${outline.height / current.height * 100}%`,
          }} />}
        </div>
        <p className="muted">Drag on the image or enter whole-pixel bounds. The outline shows the next region to add.</p>
        <div className="screen-crop-fields">{(["left", "top", "width", "height"] as const).map(field =>
          <label key={field}>{field} in pixels<input type="number" min={field === "left" || field === "top" ? 0 : 1} step={1}
            value={fields[field]} onChange={event => { setFields({ ...fields, [field]: event.target.value }); }} /></label>)}</div>
        <button type="button" disabled={regions.length >= 8} onClick={add}>Add region to check</button>
        <ol>{regions.map((region, index) => <li key={index}>
          Left {region.left}, top {region.top}, {region.width} × {region.height} pixels
          {results?.[index] && <> · {results[index].black.toLocaleString()} of {results[index].total.toLocaleString()} opaque black</>}
          <button type="button" onClick={() => setFields(fieldsOf(region))}>Show region {index + 1}</button>
          <button type="button" onClick={() => {
            setRegions(items => items.filter((_, i) => i !== index)); setResults(undefined); setNotice("");
          }}>Remove region {index + 1}</button>
        </li>)}</ol>
        <button type="button" disabled={!regions.length} onClick={() => void check()}>Check selected region pixels</button>
        <button type="button" onClick={() => { setSource(undefined); setRegions([]); setResults(undefined); setFields(initial); setNotice("Local image review cleared."); }}>Clear local image review</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
    <ScreenPngPreciseRedaction source={current?.blob ?? null} reviewed={results} disabled={disabled || busy} />
    <ScreenPngRegionReceiptReview png={current?.blob ?? null} results={results} disabled={disabled || busy}
      onRestore={(blob, regions) => load(blob, "file", regions)} />
  </details>;
}
