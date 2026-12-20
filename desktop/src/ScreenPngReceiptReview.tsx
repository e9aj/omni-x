import { useEffect, useRef, useState } from "react";
import { readScreenPngReceipt, SCREEN_PNG_RECEIPT_LIMIT, verifyScreenPngReceipt, type ScreenPngReceipt } from "./screen-png-receipt";
import { SCREEN_PNG_READBACK_LIMIT } from "./screen-png-readback";

export default function ScreenPngReceiptReview({ disabled }: { disabled: boolean }) {
  const [receipt, setReceipt] = useState<ScreenPngReceipt>();
  const [file, setFile] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef(disabled);
  latest.current = disabled;
  useEffect(() => () => { generation.current++; }, []);

  async function chooseReceipt(selected?: File) {
    const ticket = ++generation.current;
    setReceipt(undefined); setFile(undefined); setNotice(""); setBusy(false);
    if (!selected || disabled) return;
    if (!selected.size || selected.size > SCREEN_PNG_RECEIPT_LIMIT) { setNotice("Choose a PNG receipt of 2 KB or less."); return; }
    setBusy(true);
    try {
      const checked = await readScreenPngReceipt(selected);
      if (ticket === generation.current && !latest.current) setReceipt(checked);
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The receipt could not be read.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  async function compare() {
    if (!receipt || !file || disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("Checking the selected PNG locally…");
    try {
      const match = await verifyScreenPngReceipt(file, receipt);
      if (ticket === generation.current && !latest.current) setNotice(match
        ? "The PNG matches the receipt and passed structure and opacity checks."
        : "The PNG differs from the receipt.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The PNG could not be checked.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function clear() {
    generation.current++; setReceipt(undefined); setFile(undefined); setBusy(false); setNotice("");
  }
  return <details className="candidate">
    <summary>Verify a saved PNG against a portable receipt</summary>
    <p className="muted">Choose the receipt downloaded after saving a reviewed PNG, then choose the PNG. The files are checked locally. A matching digest confirms identical bytes, not who created the image or whether private details were removed.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Local receipt comparison</legend>
      <label>Receipt JSON<input type="file" accept=".json,application/json" onChange={(event) => {
        const selected = event.target.files?.[0]; event.target.value = ""; void chooseReceipt(selected);
      }} /></label>
      {receipt && <>
        <p>Receipt · {receipt.width} × {receipt.height} pixels · {receipt.bytes.toLocaleString()} bytes</p>
        <label>Saved PNG<input type="file" accept=".png,image/png" onChange={(event) => {
          const selected = event.target.files?.[0]; event.target.value = ""; setFile(undefined); setNotice("");
          if (selected && selected.size > 0 && selected.size <= SCREEN_PNG_READBACK_LIMIT) setFile(selected);
          else if (selected) setNotice("Choose a PNG of 12 MB or less.");
        }} /></label>
        <button type="button" disabled={!file} onClick={() => void compare()}>Compare selected PNG with receipt</button>
      </>}
      <button type="button" onClick={clear}>Clear receipt and file selection</button>
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
