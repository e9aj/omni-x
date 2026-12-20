export type WorkflowNode = {
  id: string;
  action: string;
  x: number;
  y: number;
  depends_on: string[];
  payload?: { prompt?: string; action?: string; connection_id?: string; model?: string; operation?: string; text?: string; source_step?: string; find?: string; replace?: string };
};
export type WorkflowItem = {
  id: string;
  name: string;
  definition: { nodes: WorkflowNode[] };
};
export type WorkflowRun = { id: string; state: string; error?: string | null; result?: Record<string, unknown> | null; created: number; finished?: number | null };

export function workflowDefinition(nodes: WorkflowNode[]) {
  return { nodes: nodes.map((node) => {
    const payload = node.payload ?? {};
    if (node.action === "text") {
      const operation = payload.operation ?? "literal";
      return { ...node, payload: { operation, ...(payload.source_step ? { source_step: payload.source_step } : { text: payload.text ?? "" }), ...(operation === "replace" ? { find: payload.find ?? "", replace: payload.replace ?? "" } : {}) } };
    }
    if (node.action === "agent") return { ...node, payload: { prompt: payload.prompt ?? "" } };
    if (node.action === "approval") return { ...node, payload: { action: payload.action ?? "" } };
    if (node.action === "external_agent") return { ...node, payload: { prompt: payload.prompt ?? "", model: payload.model ?? "", connection_id: payload.connection_id ?? "" } };
    return node;
  }) };
}
