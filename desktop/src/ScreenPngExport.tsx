import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { encodeReviewedScreenPng, screenExportSourceMatches, type ScreenExportSource } from "./screen-png-export";
import type { ScreenImageLineage } from "./screen-image-lineage";
import ScreenPngReadback from "./ScreenPngReadback";
import ScreenPngRegionReview from "./ScreenPngRegionReview";
import { createScreenPngReceipt, type ScreenPngReceipt } from "./screen-png-receipt";
import { saveReviewedJson } from "./save-reviewed-json";

type Preview = { source: ScreenExportSource; blob: Blob; url: string };

export default function ScreenPngExport({ source, readCurrent, disabled, lineage }: {
  source: ScreenExportSource;
  readCurrent: () => ScreenExportSource | null;
  disabled: boolean;
  lineage: ScreenImageLineage | null;
}) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [receipt, setReceipt] = useState<ScreenPngReceipt>();
  const [receiptConsent, setReceiptConsent] = useState(false);
  const [savingReceipt, setSavingReceipt] = useState(false);
  const receiptSource = useRef<ScreenExportSource | null>(null);
  const receiptLock = useRef(false);
  const generation = useRef(0);
  useEffect(() => {
    generation.current++;
    setPreview(null); setAcknowledged(false); setReceipt(undefined); setReceiptConsent(false);
    receiptSource.current = null; setStatus(""); setBusy(false);
    return () => { generation.current++; };
  }, [source.blob, source.revision, source.width, source.height]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);

  async function prepare() {
    if (disabled || busy || savingReceipt) return;
    const ticket = ++generation.current;
    setBusy(true); setAcknowledged(false); setPreview(null); setReceipt(undefined); setReceiptConsent(false);
    receiptSource.current = null; setStatus("Preparing a local PNG preview…");
    try {
      const blob = await encodeReviewedScreenPng(source);
      if (ticket !== generation.current || !screenExportSourceMatches(source, readCurrent())) return;
      const url = URL.createObjectURL(blob);
      setPreview({ source, blob, url });
      setStatus("Inspect this exact PNG before saving. Visible private details may remain.");
    } catch {
      if (ticket === generation.current) setStatus("The local PNG preview could not be prepared. The screenshot is unchanged.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  async function save() {
    if (!preview || !acknowledged || disabled || busy || savingReceipt) return;
    if (!screenExportSourceMatches(preview.source, readCurrent())) {
      setPreview(null); setAcknowledged(false); setStatus("The screenshot changed. Prepare a new preview."); return;
    }
    setBusy(true);
    setReceipt(undefined); setReceiptConsent(false); receiptSource.current = null;
    try {
      const bytes = new Uint8Array(await preview.blob.arrayBuffer());
      const fingerprint = await createScreenPngReceipt(preview.blob);
      if (!screenExportSourceMatches(preview.source, readCurrent())) throw new Error("stale");
      const saved = await invoke<boolean>("save_reviewed_screen_png", bytes);
      if (saved && screenExportSourceMatches(preview.source, readCurrent())) {
        receiptSource.current = preview.source; setReceipt(fingerprint);
      }
      setStatus(saved ? "Reviewed PNG saved to the selected new local file." : "Save cancelled. No file was created.");
      setAcknowledged(false);
    } catch {
      setStatus("The PNG was not confirmed saved. Choose an unused local filename and check the destination if writing failed.");
      setAcknowledged(false);
    } finally { setBusy(false); }
  }

  async function saveReceipt() {
    if (!receipt || !receiptConsent || disabled || busy || receiptLock.current) return;
    if (!receiptSource.current || !screenExportSourceMatches(receiptSource.current, readCurrent())) {
      setReceipt(undefined); setReceiptConsent(false); setStatus("The screenshot changed. Prepare a new receipt."); return;
    }
    const ticket = ++generation.current;
    receiptLock.current = true; setSavingReceipt(true); setReceiptConsent(false); setStatus("Opening the local save dialogue…");
    try {
      const saved = await saveReviewedJson("screen-png-receipt", JSON.stringify(receipt, null, 2));
      if (ticket === generation.current) setStatus(saved ? "Reviewed receipt saved as a new local JSON file." : "Save cancelled. No file was created.");
    } catch {
      if (ticket === generation.current) setStatus("Receipt save could not be confirmed. Check the chosen destination before retrying.");
    } finally { receiptLock.current = false; setSavingReceipt(false); }
  }

  const currentPreview = preview && screenExportSourceMatches(preview.source, source) ? preview : null;
  return <section className="candidate" aria-label="Export reviewed screenshot locally">
    <h4>Export reviewed screenshot</h4>
    <p className="muted">Create a new local PNG from the current image. Source metadata is removed and transparent pixels are flattened to white. Visible private details are not automatically removed. Use the crop and opaque redaction controls first. Choose a local, non-synchronised folder in the save dialog.</p>
    <div className="candidate" aria-label="Current screenshot privacy review">
      <h5>Image preparation in this window</h5>
      {lineage ? <>
        <p>Source: {lineage.source === "clipboard" ? "clipboard" : "selected local file"}. Applied operations · {lineage.crops} crops · {lineage.redactions} opaque redaction passes ({lineage.redactedRegions} selected regions) · {lineage.resizes} resizes.</p>
        {!lineage.redactions && <p role="status">No opaque image redaction has been applied to this image.</p>}
      </> : <p role="status">Image preparation history is unavailable. Inspect the full image before saving.</p>}
      <p className="muted">These counts describe operations, not proof that private information was removed. Cropping or resizing may change the visible regions. Editing recognised text changes the text review only, and never redacts image pixels.</p>
      <button type="button" disabled={disabled || busy} onClick={() => document.getElementById("screen-image-region-controls")?.focus()}>Return to image crop and redaction controls</button>
    </div>
    <button type="button" disabled={disabled || busy || savingReceipt} onClick={() => void prepare()}>{busy ? "Working locally…" : "Prepare exact PNG preview"}</button>
    {currentPreview && <>
      <img className="clipboard-image-preview" src={currentPreview.url} alt="Exact PNG prepared for local export" />
      <p>{currentPreview.blob.size.toLocaleString()} bytes · {source.width} × {source.height} pixels. Review this PNG for remaining private details.</p>
      <label><input type="checkbox" checked={acknowledged} disabled={disabled || busy} onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed the entire PNG and it contains only information I intend to save.</label>
      <button type="button" disabled={disabled || busy || savingReceipt || !acknowledged} onClick={() => void save()}>Save reviewed PNG as a new file</button>
      <button type="button" disabled={busy || savingReceipt} onClick={() => { setPreview(null); setAcknowledged(false); setStatus("PNG preview discarded."); }}>Discard PNG preview</button>
    </>}
    {status && <p role="status" className="muted">{status}</p>}
    {receipt && <div className="candidate">
      <p>The receipt contains only the PNG fingerprint, dimensions and byte count. The fingerprint can link identical copies. It does not contain the image or its path.</p>
      <label>Exact receipt JSON<textarea className="document-preview" readOnly value={JSON.stringify(receipt, null, 2)} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={receiptConsent} disabled={disabled || busy || savingReceipt}
        onChange={event => setReceiptConsent(event.target.checked)} /> I reviewed this unencrypted metadata.</label>
      <button type="button" disabled={disabled || busy || savingReceipt || !receiptConsent} onClick={() => void saveReceipt()}>Save reviewed PNG receipt as a new file</button>
      <button type="button" disabled={savingReceipt} onClick={() => { setReceipt(undefined); setReceiptConsent(false); receiptSource.current = null; }}>Clear receipt</button>
    </div>}
    <ScreenPngReadback reference={currentPreview?.blob ?? null} disabled={disabled || busy} />
    <ScreenPngRegionReview reference={currentPreview?.blob ?? null} disabled={disabled || busy || savingReceipt} />
  </section>;
}
