import { useEffect, useRef, useState } from "react";
import { compareScreenPngs, type ScreenPixelComparison } from "./screen-png-compare";
import { parseScreenPixelFields } from "./screen-png-region-check";
import { SCREEN_PNG_READBACK_LIMIT } from "./screen-png-readback";
import ScreenPixelChangeMap from "./ScreenPixelChangeMap";

type Fields = { left: string; top: string; width: string; height: string };
const INITIAL: Fields = { left: "0", top: "0", width: "1", height: "1" };

export default function ScreenPngComparison({ disabled }: { disabled: boolean }) {
  const [before, setBefore] = useState<File>();
  const [after, setAfter] = useState<File>();
  const [useRegion, setUseRegion] = useState(false);
  const [showMap, setShowMap] = useState(false);
  const [fields, setFields] = useState<Fields>(INITIAL);
  const [result, setResult] = useState<ScreenPixelComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ disabled });
  live.current = { disabled };
  useEffect(() => () => { generation.current++; }, []);
  function reset() { setResult(undefined); setNotice(""); }
  function choose(file: File | undefined, which: "before" | "after") {
    generation.current++; setBusy(false); reset();
    const valid = file && file.size > 0 && file.size <= SCREEN_PNG_READBACK_LIMIT ? file : undefined;
    if (which === "before") setBefore(valid); else setAfter(valid);
    if (file && !valid) setNotice("Choose a reviewed PNG of 12 MB or less.");
  }
  async function compare() {
    if (disabled || busy || !before || !after) return;
    const ticket = ++generation.current;
    setBusy(true); reset(); setNotice("Checking both selected PNGs locally…");
    try {
      const region = useRegion ? parseScreenPixelFields(fields) : null;
      const checked = await compareScreenPngs(before, after, region, undefined, showMap);
      if (ticket !== generation.current || live.current.disabled) return;
      setResult(checked); setNotice("Pixel comparison finished. Changes alone cannot establish that private content was removed.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The PNGs could not be compared.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function clear() {
    generation.current++; setBefore(undefined); setAfter(undefined); setUseRegion(false);
    setFields(INITIAL); setShowMap(false); setBusy(false); reset();
  }
  return <details className="candidate">
    <summary>Compare two saved PNGs locally</summary>
    <p>Compare two OMNI-X reviewed, metadata-free PNGs of equal dimensions, up to 2 MP and 12 MB each. The check counts changed pixels at matching coordinates. It cannot prove redaction or detect private details. No files are uploaded or written.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Local pixel comparison</legend>
      {(["before", "after"] as const).map(which => <label key={which}>{which === "before" ? "Before PNG" : "After PNG"}
        <input type="file" accept=".png,image/png" onChange={event => {
          const file = event.target.files?.[0]; event.target.value = ""; choose(file, which);
        }} />
        <small>{(which === "before" ? before : after)?.name ?? "No file selected"}</small>
      </label>)}
      <label className="checkbox-row"><input type="checkbox" checked={useRegion} onChange={event => { setUseRegion(event.target.checked); reset(); }} /> Count changes inside and outside a specified region</label>
      {useRegion && <fieldset><legend>Whole-pixel region</legend>
        {(["left", "top", "width", "height"] as const).map(field => <label key={field}>{field}
          <input inputMode="numeric" value={fields[field]} maxLength={7} onChange={event => {
            setFields(previous => ({ ...previous, [field]: event.target.value })); reset();
          }} /></label>)}
      </fieldset>}
      <label className="checkbox-row"><input type="checkbox" checked={showMap} onChange={event => { setShowMap(event.target.checked); reset(); }} /> Prepare a local changed-pixel map</label>
      <button type="button" disabled={!before || !after} onClick={() => void compare()}>Compare selected PNGs</button>
      {result && <div aria-label="Pixel comparison result">
        <p>{result.width} × {result.height} · {result.changed.toLocaleString()} of {result.total.toLocaleString()} pixels changed.</p>
        <p>{result.bounds ? `Changed bounds · left ${result.bounds.left}, top ${result.bounds.top}, width ${result.bounds.width}, height ${result.bounds.height}` : "No changed pixels."}</p>
        {result.map && <ScreenPixelChangeMap map={result.map} width={result.width} height={result.height} changed={result.changed} />}
        {result.region && <p>Inside region · {result.inside?.toLocaleString()} changed. Outside region · {result.outside?.toLocaleString()} changed.</p>}
      </div>}
      <button type="button" onClick={clear}>Clear selected PNGs and results</button>
    </fieldset>
    <p role="status">{notice}</p>
  </details>;
}
