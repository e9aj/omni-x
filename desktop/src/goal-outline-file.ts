export type GoalOutline = { objective: string; criteria: string[] };
export type GoalOutlineUndo = { before: [string, string]; after: [string, string] };

/** Restore text only while the staged outline is still exactly unchanged. */
export function previousGoalOutline(undo: GoalOutlineUndo | undefined, objective: string, criteria: string): [string, string] | null {
  return undo && undo.after[0] === objective && undo.after[1] === criteria ? [...undo.before] : null;
}
export const GOAL_OUTLINE_FILE_LIMIT = 64 * 1024;
const FORMAT = "omnix-goal-outline-v1";
const CREDENTIAL_MARKER = /\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*\S+|\bbearer\s+[A-Za-z0-9._~+/-]{12,}|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}/iu;

function validateOutline(value: GoalOutline): void {
  const forbidden = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u202a-\u202e\u2060-\u206f]/u;
  if (!value || typeof value.objective !== "string" || !value.objective.trim() || value.objective.length > 3000 || forbidden.test(value.objective) ||
      !Array.isArray(value.criteria) || value.criteria.length < 1 || value.criteria.length > 10 ||
      value.criteria.some(item => typeof item !== "string" || !item.trim() || item.length > 500 || /[\r\n]/u.test(item) || forbidden.test(item)) ||
      new Set(value.criteria.map(item => item.trim().toLocaleLowerCase())).size !== value.criteria.length) {
    throw new Error("Use an objective up to 3,000 characters and 1–10 distinct single-line criteria of up to 500 characters each.");
  }
  if ([value.objective, ...value.criteria].some(text => CREDENTIAL_MARKER.test(text))) throw new Error("Remove possible credentials before transferring a goal outline.");
}

export function buildGoalOutlineFile(value: GoalOutline): string {
  validateOutline(value);
  const json = JSON.stringify({ format: FORMAT, objective: value.objective, criteria: value.criteria }, null, 2);
  if (new TextEncoder().encode(json).byteLength > GOAL_OUTLINE_FILE_LIMIT) throw new Error("The outline exceeds the local file limit.");
  return json;
}

export function parseGoalOutlineFile(json: string): GoalOutline {
  if (typeof json !== "string" || new TextEncoder().encode(json).byteLength > GOAL_OUTLINE_FILE_LIMIT) throw new Error("The outline exceeds the local file limit.");
  let parsed: unknown;
  try { parsed = JSON.parse(json); } catch { throw new Error("The outline is not valid JSON."); }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed) || JSON.stringify(parsed, null, 2) !== json.replace(/\r\n/g, "\n").trimEnd()) throw new Error("Choose an unchanged OMNI-X outline export.");
  const root = parsed as Record<string, unknown>;
  if (Object.keys(root).sort().join(",") !== "criteria,format,objective" || root.format !== FORMAT) throw new Error("This is not a supported OMNI-X outline export.");
  const value = { objective: root.objective, criteria: root.criteria } as GoalOutline;
  validateOutline(value);
  return value;
}
