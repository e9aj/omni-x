export type BrainCanvas = {
  nodes: Array<{ id: string; path: string; x: number; y: number }>;
  edges: Array<{ source: string; target: string }>;
  viewport: { x: number; y: number; zoom: number };
};

/** Resolve links in linear time while retaining the first node for each path. */
export function resolveBrainCanvasLinks(canvas: BrainCanvas) {
  const nodes = new Map<string, BrainCanvas["nodes"][number]>();
  for (const node of canvas.nodes) if (!nodes.has(node.path)) nodes.set(node.path, node);
  return canvas.edges.flatMap(edge => {
    const source = nodes.get(edge.source), target = nodes.get(edge.target);
    return source && target ? [{ edge, source, target }] : [];
  });
}
