import { useEffect, useRef, useState } from "react";
import type { PixelCrop } from "./screen-crop";
import type { ScreenRegionPixelResult } from "./screen-png-region-check";
import { createScreenRegionReceipt, readScreenRegionReceipt, verifyScreenRegionReceipt,
  type ScreenRegionReceipt } from "./screen-png-region-receipt";
import { SCREEN_PNG_READBACK_LIMIT } from "./screen-png-readback";
import { saveReviewedJson } from "./save-reviewed-json";

export default function ScreenPngRegionReceiptReview({ png, results, disabled, onRestore }: {
  png: Blob | null; results?: ScreenRegionPixelResult[]; disabled: boolean;
  onRestore: (png: Blob, regions: PixelCrop[]) => Promise<boolean>;
}) {
  const [exported, setExported] = useState<{ png: Blob; results: ScreenRegionPixelResult[]; receipt: ScreenRegionReceipt; text: string }>();
  const [consent, setConsent] = useState(false);
  const [receipt, setReceipt] = useState<ScreenRegionReceipt>();
  const [file, setFile] = useState<Blob>();
  const [verified, setVerified] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const saveLock = useRef(false);
  const mounted = useRef(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ png, results, disabled, receipt, file });
  live.current = { png, results, disabled, receipt, file };
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    generation.current++; setExported(undefined); setConsent(false); setBusy(false);
    return () => { generation.current++; };
  }, [png, results]);
  const currentExport = exported && exported.png === png && exported.results === results ? exported : undefined;

  async function prepare() {
    if (!png || !results?.length || disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setExported(undefined); setConsent(false); setNotice("");
    try {
      const prepared = await createScreenRegionReceipt(png, results);
      if (ticket !== generation.current || live.current.disabled || live.current.png !== png || live.current.results !== results) return;
      setExported({ png, results, receipt: prepared, text: JSON.stringify(prepared, null, 2) });
      setNotice("Exact region metadata prepared. Review it before saving.");
    } catch { if (ticket === generation.current) setNotice("The region review could not be reverified. Check the selected pixels again."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function save() {
    if (!currentExport || !consent || disabled || busy || saveLock.current ||
        live.current.disabled || live.current.png !== currentExport.png || live.current.results !== currentExport.results) return;
    const ticket = ++generation.current;
    saveLock.current = true; setSaving(true); setConsent(false); setNotice("Opening the local save dialogue…");
    try {
      const saved = await saveReviewedJson("screen-region-receipt", currentExport.text);
      if (ticket === generation.current) setNotice(saved ? "Reviewed receipt saved as a new local JSON file." : "Save cancelled. No file was created.");
    } catch {
      if (ticket === generation.current) setNotice("Receipt save could not be confirmed. Check the chosen destination before retrying.");
    } finally { saveLock.current = false; if (mounted.current) setSaving(false); }
  }
  async function chooseReceipt(selected?: File) {
    const ticket = ++generation.current;
    setReceipt(undefined); setFile(undefined); setVerified(false); setNotice("");
    if (!selected || disabled) return;
    setBusy(true);
    try {
      const parsed = await readScreenRegionReceipt(selected);
      if (ticket === generation.current && !live.current.disabled) setReceipt(parsed);
    } catch { if (ticket === generation.current) setNotice("The region receipt could not be read."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function verify(restore: boolean) {
    if (!receipt || !file || disabled || busy || (restore && !verified)) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && !live.current.disabled &&
      live.current.receipt === receipt && live.current.file === file;
    setBusy(true); setNotice("Rechecking the selected PNG and every recorded region locally…");
    try {
      const regions = await verifyScreenRegionReceipt(file, receipt);
      if (!current()) return;
      if (restore) {
        setVerified(false);
        const opened = await onRestore(file, regions);
        if (ticket === generation.current) setNotice(opened ? "Verified regions opened in the local pixel review." : "The region selection could not be opened.");
      } else { setVerified(true); setNotice("The exact PNG and all recorded pixel counts match. This does not establish privacy."); }
    } catch (error) {
      if (current()) { setVerified(false); setNotice(error instanceof Error ? error.message : "The PNG could not be rechecked."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function clear() {
    generation.current++; setExported(undefined); setConsent(false); setReceipt(undefined); setFile(undefined);
    setVerified(false); setBusy(false); setNotice("");
  }

  return <details className="candidate">
    <summary>Export or reopen a local PNG region review</summary>
    <p className="muted">The unencrypted receipt contains the PNG fingerprint, dimensions, selected pixel bounds and opaque-black counts. It contains no image or path. Fingerprints can link identical images. A match cannot establish that private details were removed.</p>
    <fieldset disabled={disabled || busy || saving}>
      <legend>Portable region review</legend>
      <button type="button" disabled={!png || !results?.length} onClick={() => void prepare()}>Prepare checked region receipt</button>
      {currentExport && <>
        <label>Exact receipt JSON<textarea className="document-preview" readOnly value={currentExport.text} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed this unencrypted metadata.</label>
        <button type="button" disabled={!consent} onClick={() => void save()}>Save reviewed region receipt as a new file</button>
      </>}
      <label>Choose region receipt JSON<input type="file" accept=".json,application/json" onChange={event => {
        const selected = event.target.files?.[0]; event.target.value = ""; void chooseReceipt(selected);
      }} /></label>
      {receipt && <>
        <p>Receipt · {receipt.png.width} × {receipt.png.height} pixels · {receipt.regions.length} regions. Pixel claims remain unverified until the PNG is checked.</p>
        <label>Choose matching saved PNG<input type="file" accept=".png,image/png" onChange={event => {
          const selected = event.target.files?.[0]; event.target.value = ""; setVerified(false); setNotice("");
          if (selected && selected.size > 0 && selected.size <= SCREEN_PNG_READBACK_LIMIT) setFile(selected);
          else { setFile(undefined); if (selected) setNotice("Choose a PNG of 12 MB or less."); }
        }} /></label>
        <button type="button" disabled={!file} onClick={() => void verify(false)}>Verify selected PNG and regions</button>
        {verified && <button type="button" onClick={() => {
          if (window.confirm("Open these verified regions in the pixel review? The current local region selection will be replaced.")) void verify(true);
        }}>Open verified region selection</button>}
      </>}
      <button type="button" onClick={clear}>Clear receipt review</button>
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
