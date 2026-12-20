import { useEffect, useRef, useState } from "react";
import { compareScreenPngs, type ScreenPixelComparison } from "./screen-png-compare";
import { parseScreenPixelFields } from "./screen-png-region-check";
import ScreenPixelChangeMap from "./ScreenPixelChangeMap";
import { currentScreenComparisonPng, selectScreenComparisonPng, type ScreenPngComparisonSelection } from "./screen-png-comparison-selection";
import { screenComparisonBoundsFields } from "./screen-comparison-bounds";

type Fields = { left: string; top: string; width: string; height: string };
const INITIAL: Fields = { left: "0", top: "0", width: "1", height: "1" };

export default function ScreenPngComparison({ reference, disabled }: { reference: Blob | null; disabled: boolean }) {
  const [before, setBefore] = useState<ScreenPngComparisonSelection | null>(null);
  const [after, setAfter] = useState<ScreenPngComparisonSelection | null>(null);
  const [useRegion, setUseRegion] = useState(false);
  const [showMap, setShowMap] = useState(false);
  const [fields, setFields] = useState<Fields>(INITIAL);
  const [result, setResult] = useState<ScreenPixelComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ disabled, reference });
  live.current = { disabled, reference };
  useEffect(() => () => { generation.current++; }, []);
  useEffect(() => {
    generation.current++;
    setBusy(false); setResult(undefined); setNotice("");
    setBefore(value => currentScreenComparisonPng(value, reference) ? value : null);
    setAfter(value => currentScreenComparisonPng(value, reference) ? value : null);
    return () => { generation.current++; };
  }, [reference, disabled]);
  function reset() { setResult(undefined); setNotice(""); }
  function choose(blob: Blob | null | undefined, kind: ScreenPngComparisonSelection["kind"], which: "before" | "after") {
    generation.current++; setBusy(false); reset();
    const valid = selectScreenComparisonPng(blob, kind);
    if (which === "before") setBefore(valid); else setAfter(valid);
    if (blob && !valid) setNotice("Choose a reviewed PNG of 12 MB or less.");
  }
  async function compare() {
    const first = currentScreenComparisonPng(before, reference), second = currentScreenComparisonPng(after, reference);
    if (disabled || busy || !first || !second || first === second) return;
    const ticket = ++generation.current;
    setBusy(true); reset(); setNotice("Checking both selected PNGs locally…");
    try {
      const region = useRegion ? parseScreenPixelFields(fields) : null;
      const checked = await compareScreenPngs(first, second, region, undefined, showMap);
      if (ticket !== generation.current || live.current.disabled ||
          currentScreenComparisonPng(before, live.current.reference) !== first ||
          currentScreenComparisonPng(after, live.current.reference) !== second) return;
      setResult(checked); setNotice("Pixel comparison finished. Changes alone cannot establish that private content was removed.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The PNGs could not be compared.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function clear() {
    generation.current++; setBefore(null); setAfter(null); setUseRegion(false);
    setFields(INITIAL); setShowMap(false); setBusy(false); reset();
  }
  return <details className="candidate">
    <summary>Compare reviewed PNGs locally</summary>
    <p>Compare a prepared preview or selected saved PNGs of equal dimensions, up to 2 MP and 12 MB each. The check counts changed pixels at matching coordinates. It cannot prove redaction or detect private details. No files are uploaded or written.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Local pixel comparison</legend>
      {(["before", "after"] as const).map(which => {
        const selection = which === "before" ? before : after;
        const current = currentScreenComparisonPng(selection, reference);
        return <fieldset key={which}><legend>{which === "before" ? "Before PNG" : "After PNG"}</legend>
          <label>Choose saved PNG<input type="file" accept=".png,image/png" onChange={event => {
            const file = event.target.files?.[0]; event.target.value = ""; choose(file, "file", which);
          }} /></label>
          {reference && <button type="button" onClick={() => choose(reference, "prepared", which)}>Use prepared preview</button>}
          <small>{!current ? "No PNG selected" : selection?.kind === "prepared" ? "Prepared preview" :
            current instanceof File ? current.name : "Selected PNG"}</small>
          {selection && <button type="button" onClick={() => choose(null, "file", which)}>Clear selection</button>}
        </fieldset>;
      })}
      <label className="checkbox-row"><input type="checkbox" checked={useRegion} onChange={event => { setUseRegion(event.target.checked); reset(); }} /> Count changes inside and outside a specified region</label>
      {useRegion && <fieldset><legend>Whole-pixel region</legend>
        {(["left", "top", "width", "height"] as const).map(field => <label key={field}>{field}
          <input inputMode="numeric" value={fields[field]} maxLength={7} onChange={event => {
            setFields(previous => ({ ...previous, [field]: event.target.value })); reset();
          }} /></label>)}
      </fieldset>}
      <label className="checkbox-row"><input type="checkbox" checked={showMap} onChange={event => { setShowMap(event.target.checked); reset(); }} /> Prepare a local changed-pixel map</label>
      <button type="button" disabled={!currentScreenComparisonPng(before, reference) || !currentScreenComparisonPng(after, reference) ||
        currentScreenComparisonPng(before, reference) === currentScreenComparisonPng(after, reference)} onClick={() => void compare()}>Compare selected PNGs</button>
      {result && <div aria-label="Pixel comparison result">
        <p>{result.width} × {result.height} · {result.changed.toLocaleString()} of {result.total.toLocaleString()} pixels changed.</p>
        <p>{result.bounds ? `Changed bounds · left ${result.bounds.left}, top ${result.bounds.top}, width ${result.bounds.width}, height ${result.bounds.height}` : "No changed pixels."}</p>
        {result.bounds && <button type="button" onClick={() => {
          try {
            const next = screenComparisonBoundsFields(result);
            if (!next) return;
            setFields(next); setUseRegion(true); reset();
            setNotice("Changed bounds copied to the region fields. Review or edit them, then compare again for inside and outside counts.");
          } catch { setNotice("The changed bounds could not be used as a region."); }
        }}>Use changed bounds as comparison region</button>}
        {result.map && <ScreenPixelChangeMap map={result.map} width={result.width} height={result.height} changed={result.changed} />}
        {result.region && <p>Inside region · {result.inside?.toLocaleString()} changed. Outside region · {result.outside?.toLocaleString()} changed.</p>}
      </div>}
      <button type="button" onClick={clear}>Clear selected PNGs and results</button>
    </fieldset>
    <p role="status">{notice}</p>
  </details>;
}
