import { useMemo, type Dispatch, type SetStateAction } from "react";
import { resolveBrainCanvasLinks, type BrainCanvas } from "./brain-canvas-layout";

export default function BrainCanvasView({ canvas, setCanvas, selected, zoom, setZoom, pan, connected, move, connect, save, onOpen }: {
  canvas: BrainCanvas; setCanvas: Dispatch<SetStateAction<BrainCanvas>>; selected?: string;
  zoom: number; setZoom: Dispatch<SetStateAction<number>>; pan: { x: number; y: number };
  connected: boolean; move: (dx: number, dy: number) => void; connect: (path: string) => void; save: () => Promise<void>; onOpen?: (path: string) => void;
}) {
  const links = useMemo(() => resolveBrainCanvasLinks(canvas), [canvas]);
  return <div className="memory-graph">
    <h3>Infinite canvas</h3>
    <p className="muted">Select two notes to connect them. Drag cards or use arrow keys to move them.</p>
    <div className="memory-toolbar">
      <button onClick={() => setZoom(value => Math.min(2, value + 0.1))}>Zoom in</button>
      <button onClick={() => setZoom(value => Math.max(0.5, value - 0.1))}>Zoom out</button>
      <button onClick={() => move(-80, 0)}>Pan left</button><button onClick={() => move(80, 0)}>Pan right</button>
      <button onClick={() => move(0, -80)}>Pan up</button><button onClick={() => move(0, 80)}>Pan down</button>
      <button disabled={!connected} onClick={() => void save()}>Save layout</button>
    </div>
    <div className="canvas-viewport"><div className="workflow-canvas"
      style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`, transformOrigin: "top left" }}>
      <svg className="canvas-links" aria-hidden="true">{links.map(({ edge, source, target }) =>
        <line key={`${edge.source}-${edge.target}`} x1={source.x + 60} y1={source.y + 30} x2={target.x + 60} y2={target.y + 30} />)}</svg>
      {canvas.nodes.map(node => <article className={`candidate workflow-node${selected === node.path ? " active" : ""}`}
        draggable role="button" tabIndex={0} aria-label={`${node.path}, press Enter to connect or use arrow keys to move`}
        key={node.id} style={{ left: node.x, top: node.y }} onClick={() => connect(node.path)} onDoubleClick={() => onOpen?.(node.path)} onKeyDown={event => {
          if (event.key === "Enter" || event.key === " ") { event.preventDefault(); connect(node.path); return; }
          if (event.key === "o" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); onOpen?.(node.path); return; }
          const delta: Record<string, [number, number]> = { ArrowLeft: [-20, 0], ArrowRight: [20, 0], ArrowUp: [0, -20], ArrowDown: [0, 20] };
          const offset = delta[event.key];
          if (!offset) return;
          event.preventDefault();
          setCanvas(previous => ({ ...previous, nodes: previous.nodes.map(item => item.id === node.id
            ? { ...item, x: Math.max(0, item.x + offset[0]), y: Math.max(0, item.y + offset[1]) } : item) }));
        }} onDragEnd={event => {
          const rect = event.currentTarget.parentElement?.getBoundingClientRect();
          if (!rect) return;
          const x = Math.max(0, (event.clientX - rect.left) / zoom - 60);
          const y = Math.max(0, (event.clientY - rect.top) / zoom - 30);
          setCanvas(previous => ({ ...previous, nodes: previous.nodes.map(item => item.id === node.id ? { ...item, x, y } : item) }));
        }}><strong>{node.path}</strong></article>)}
    </div></div>
  </div>;
}
