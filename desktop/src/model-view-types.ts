import type { LocalModelProbeEvidence } from "./ModelProbeEvidence";

export type ModelInfo = {
  id: string; owned_by: string; free: boolean; display_name?: string; billing_source?: string;
  context_length?: number; capabilities: Record<string, boolean>; local_probe?: LocalModelProbeEvidence | null;
  tool_probe_scope?: string | null; tool_probe_gateway?: string | null;
};
