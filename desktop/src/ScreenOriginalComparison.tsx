import { useEffect, useRef, useState } from "react";
import { compareRetainedScreenImages, type ScreenImageSnapshot } from "./screen-original-comparison";
import type { ScreenPixelComparison } from "./screen-png-compare";

export default function ScreenOriginalComparison({ original, current, revision, disabled }: {
  original: ScreenImageSnapshot; current: ScreenImageSnapshot; revision: number; disabled: boolean;
}) {
  const [visible, setVisible] = useState(false);
  const [result, setResult] = useState<ScreenPixelComparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ original, current, revision, disabled });
  live.current = { original, current, revision, disabled };
  useEffect(() => {
    generation.current++; setVisible(false); setResult(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [original, current.blob, current.url, current.width, current.height, revision]);
  function hide() {
    generation.current++; setVisible(false); setResult(undefined); setBusy(false); setNotice("");
  }
  async function compare() {
    if (disabled || busy || !visible) return;
    const ticket = ++generation.current;
    const valid = () => ticket === generation.current && !live.current.disabled && live.current.original === original &&
      live.current.current.blob === current.blob && live.current.current.url === current.url && live.current.revision === revision;
    setBusy(true); setResult(undefined); setNotice("Comparing retained pixels locally…");
    try {
      const checked = await compareRetainedScreenImages(original, current, valid);
      if (valid()) { setResult(checked); setNotice("Pixel comparison finished. Changes do not establish that private details were removed."); }
    } catch (error) {
      if (valid()) setNotice(error instanceof Error ? error.message : "The retained images could not be compared.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Review retained original before restoring or forgetting</summary>
    <p>The original may contain private pixels removed from the current image. Opening this review displays the already-retained original locally. No additional image is saved or sent.</p>
    {!visible ? <button type="button" disabled={disabled} onClick={() => setVisible(true)}>Show original and current images</button> : <>
      <figure><img className="clipboard-image-preview" src={original.url} alt="Retained original screenshot, which may contain private details" />
        <figcaption>Retained original · {original.width} × {original.height}</figcaption></figure>
      <figure><img className="clipboard-image-preview" src={current.url} alt="Current reviewed screenshot" />
        <figcaption>Current review · {current.width} × {current.height}</figcaption></figure>
      <p>Pixel comparison uses matching coordinates only. Crops or resizing can change alignment even if dimensions match.</p>
      <button type="button" disabled={disabled || busy || original.width !== current.width || original.height !== current.height}
        onClick={() => void compare()}>Compare matching pixels</button>
      {(original.width !== current.width || original.height !== current.height) && <p>Different dimensions prevent a coordinate comparison.</p>}
      {result && <p>{result.changed.toLocaleString()} of {result.total.toLocaleString()} pixels differ. {result.bounds
        ? `Changed bounds: left ${result.bounds.left}, top ${result.bounds.top}, width ${result.bounds.width}, height ${result.bounds.height}.`
        : "No changed pixels."}</p>}
      <button type="button" onClick={hide}>Hide original and clear comparison</button>
    </>}
    <p role="status">{notice}</p>
  </details>;
}
