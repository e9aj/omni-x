import { useEffect, useRef, useState } from "react";
import { screenChangeMapRgba } from "./screen-png-compare";

export default function ScreenPixelChangeMap({ map, width, height, changed }: {
  map: Uint8Array; width: number; height: number; changed: number;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [zoom, setZoom] = useState(1);
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    try {
      const context = canvas.current?.getContext("2d");
      if (!context) throw new Error("Canvas unavailable.");
      const pixels = context.createImageData(width, height);
      pixels.data.set(screenChangeMapRgba(map, width, height));
      context.putImageData(pixels, 0, 0);
      setUnavailable(false);
    } catch { setUnavailable(true); }
  }, [map, width, height]);
  return <section className="candidate" aria-label="Changed-pixel map">
    <h5>Changed-pixel map</h5>
    <p>White pixels changed. Black pixels stayed the same. The map contains no original colours or text, but its shapes may still reveal information. It cannot establish that redaction succeeded.</p>
    <div role="group" aria-label="Map zoom">
      {[1, 2, 4].map(level => <button key={level} type="button" aria-pressed={zoom === level} onClick={() => setZoom(level)}>{level}×</button>)}
    </div>
    <div role="region" aria-label="Scrollable changed-pixel map" tabIndex={0}
      style={{ overflow: "auto", maxHeight: "24rem", maxWidth: "100%" }}>
      <canvas ref={canvas} width={width} height={height} role="img"
        aria-label={`Changed-pixel map, ${width} by ${height} pixels, ${changed} changed`}
        style={{ width: `${width * zoom}px`, height: `${height * zoom}px`, maxWidth: "none", imageRendering: "pixelated" }} />
    </div>
    {unavailable && <p role="status">The map could not be drawn. The text counts remain available.</p>}
  </section>;
}
