import { useEffect, useRef, useState } from "react";
import { SCREEN_PNG_READBACK_LIMIT, verifyScreenPngReadback } from "./screen-png-readback";
import ScreenPngReceiptReview from "./ScreenPngReceiptReview";
import ScreenPngRegionReview from "./ScreenPngRegionReview";
import ScreenPngComparison from "./ScreenPngComparison";

export default function ScreenPngReadback({ reference, disabled }: { reference: Blob | null; disabled: boolean }) {
  const [result, setResult] = useState<Awaited<ReturnType<typeof verifyScreenPngReadback>>>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const latest = useRef(reference);
  latest.current = reference;
  useEffect(() => {
    generation.current++; setResult(undefined); setNotice(""); setBusy(false);
    return () => { generation.current++; };
  }, [reference]);

  async function choose(file?: File) {
    const ticket = ++generation.current, expected = reference;
    setResult(undefined); setNotice(""); setBusy(false);
    if (!file || disabled) return;
    if (!file.size || file.size > SCREEN_PNG_READBACK_LIMIT) { setNotice("Choose a PNG of 12 MB or less."); return; }
    setBusy(true);
    try {
      const checked = await verifyScreenPngReadback(file, expected);
      if (ticket !== generation.current || latest.current !== expected) return;
      setResult(checked);
      setNotice(checked.exactMatch === false ? "The selected file differs from the prepared PNG." :
        checked.exactMatch === true ? "The selected file exactly matches the prepared PNG." :
        "PNG structure and opaque pixels checked. No prepared preview was available for an exact comparison.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The PNG could not be checked locally.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <><details className="candidate">
    <summary>Verify a saved PNG locally</summary>
    <p>Choose the saved file to check its PNG structure, checksums, metadata removal and opaque pixels. If an exact preview is still available, the file is also compared byte for byte. This cannot prove that visible private details were removed.</p>
    <label>Saved PNG file<input type="file" accept=".png,image/png" disabled={disabled || busy} onChange={event => {
      const file = event.target.files?.[0]; event.target.value = ""; void choose(file);
    }} /></label>
    {result && <p>{result.width} × {result.height} pixels · {result.bytes.toLocaleString()} bytes · no extra PNG chunks or transparent pixels detected.</p>}
    {notice && <p role="status">{notice}</p>}
    {(result || notice) && <button type="button" disabled={busy} onClick={() => { generation.current++; setResult(undefined); setNotice(""); }}>Clear verification</button>}
  </details><ScreenPngReceiptReview disabled={disabled || busy} />
    <ScreenPngRegionReview reference={reference} disabled={disabled || busy} />
    <ScreenPngComparison reference={reference} disabled={disabled || busy} /></>;
}
