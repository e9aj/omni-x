import { useEffect, useState } from "react";
import type { PixelCrop } from "./screen-crop";
import { previewScreenRegionEdit, screenRegionEditMatches, type ScreenRegionEdit } from "./screen-redaction-queue-edit";

const FIELDS = ["left", "top", "width", "height"] as const;
type Fields = Record<typeof FIELDS[number], string>;
const fieldsFrom = (region: PixelCrop): Fields => ({
  left: String(region.left), top: String(region.top), width: String(region.width), height: String(region.height),
});
function regionFrom(fields: Fields): PixelCrop {
  if (FIELDS.some((key) => !/^(0|[1-9]\d*)$/.test(fields[key]))) throw new Error("Enter whole-pixel coordinates.");
  return { left: Number(fields.left), top: Number(fields.top), width: Number(fields.width), height: Number(fields.height) };
}

export default function ScreenRedactionQueue({ regions, imageUrl, width, height, disabled, onChange }: {
  regions: PixelCrop[]; imageUrl: string; width: number; height: number; disabled: boolean; onChange: (regions: PixelCrop[]) => void;
}) {
  const [index, setIndex] = useState<number | null>(null);
  const [fields, setFields] = useState<Fields | null>(null);
  const [review, setReview] = useState<ScreenRegionEdit | null>(null);
  const [message, setMessage] = useState("");
  const queueKey = JSON.stringify(regions);
  function clear() { setIndex(null); setFields(null); setReview(null); }
  useEffect(() => { clear(); setMessage(""); }, [imageUrl, width, height, queueKey]);
  let current: PixelCrop | null = null;
  try { if (fields) current = regionFrom(fields); } catch { /* Invalid input stays editable. */ }
  const validReview = review && current && index === review.index &&
    screenRegionEditMatches(review, regions, imageUrl, width, height, current) ? review : null;
  function preview() {
    if (disabled || index === null || !fields) return;
    try {
      setReview(previewScreenRegionEdit(regions, index, regionFrom(fields), imageUrl, width, height));
      setMessage("Inspect the outlined region before updating the queue.");
    } catch (error) { setReview(null); setMessage(error instanceof Error ? error.message : "Invalid region."); }
  }
  function apply() {
    if (disabled || !validReview || !current || !screenRegionEditMatches(validReview, regions, imageUrl, width, height, current)) return;
    onChange(regions.map((region, position) => position === validReview.index ? validReview.next : region));
    clear(); setMessage("Queued region updated. Preview the combined redactions before applying them.");
  }
  return <div className="candidate" aria-label="Queued screenshot redactions">
    <p>Queued regions are local pixel rectangles. Adjust a region or review the combined preview before applying.</p>
    <ol>{regions.map((region, position) => <li key={position}>
      Left {region.left}, top {region.top}, {region.width} × {region.height} pixels
      <button type="button" disabled={disabled} onClick={() => {
        setIndex(position); setFields(fieldsFrom(region)); setReview(null); setMessage("");
      }}>Adjust region {position + 1}</button>
      <button type="button" disabled={disabled} onClick={() => onChange(regions.filter((_, item) => item !== position))}>Remove region {position + 1}</button>
    </li>)}</ol>
    {index !== null && fields && <fieldset disabled={disabled}>
      <legend>Adjust queued region {index + 1}</legend>
      <div className="screen-crop-fields">{FIELDS.map((field) => <label key={field}>{field} in pixels
        <input type="number" min={field === "left" || field === "top" ? 0 : 1} step={1} value={fields[field]}
          onChange={(event) => { setFields({ ...fields, [field]: event.target.value }); setReview(null); setMessage(""); }} /></label>)}</div>
      <button type="button" onClick={preview}>Preview region adjustment</button>
      {validReview && <><div className="screen-crop-image">
        <img className="clipboard-image-preview" src={imageUrl} alt="Screenshot with proposed region outlined" />
        <span className="screen-crop-outline" aria-hidden="true" style={{
          left: `${validReview.next.left / width * 100}%`, top: `${validReview.next.top / height * 100}%`,
          width: `${validReview.next.width / width * 100}%`, height: `${validReview.next.height / height * 100}%`,
        }} />
      </div><p>Outlined area: left {validReview.next.left}, top {validReview.next.top}, {validReview.next.width} × {validReview.next.height} pixels. The image remains unchanged.</p>
        <button type="button" onClick={apply}>Update reviewed queue region</button></>}
      <button type="button" onClick={() => { clear(); setMessage("Region adjustment cancelled."); }}>Cancel adjustment</button>
    </fieldset>}
    {message && <p role="status">{message}</p>}
  </div>;
}
