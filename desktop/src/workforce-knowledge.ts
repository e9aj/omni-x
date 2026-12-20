export type WorkforceNoteReference = { path: string; sha256: string; bytes: number };
export type WorkforceKnowledgeRoute = { provider: string; model: string; sha256: string };
export type WorkforceKnowledge = { version: 1; reviewed: true; route: WorkforceKnowledgeRoute; notes: WorkforceNoteReference[] };

export function checkedWorkforceRoute(raw: unknown): WorkforceKnowledgeRoute {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("The configured provider could not be verified.");
  const route = raw as WorkforceKnowledgeRoute;
  if (Object.keys(route).sort().join(",") !== "model,provider,sha256" ||
      [route.provider, route.model].some((value) => typeof value !== "string" || !value.length || value.length > 200 || /[\u0000-\u001f\u007f]/u.test(value)) ||
      typeof route.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(route.sha256)) throw new Error("The configured provider could not be verified.");
  return route;
}

export function validWorkforceNotePath(path: string): boolean {
  return typeof path === "string" && path.length > 0 && path.length <= 400 &&
    !/[\u0000-\u001f\u007f\\:]/u.test(path) && !path.startsWith("/") &&
    path.split("/").every((part) => !!part && !part.startsWith(".")) && /\.md$/i.test(path);
}

/** Fingerprint only after an explicit local read for review. */
export async function fingerprintWorkforceNote(path: string, raw: unknown): Promise<{ reference: WorkforceNoteReference; content: string }> {
  if (!validWorkforceNotePath(path) || !raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Brain note unavailable.");
  const note = raw as { path?: unknown; content?: unknown };
  if (note.path !== path || typeof note.content !== "string" || note.content.length > 4000) throw new Error("Brain note unavailable.");
  const bytes = new TextEncoder().encode(note.content);
  if (!bytes.length || bytes.length > 4000) throw new Error("Select a Brain note of 1–4,000 UTF-8 bytes.");
  const sha256 = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    (byte) => byte.toString(16).padStart(2, "0")).join("");
  return { reference: { path, sha256, bytes: bytes.length }, content: note.content };
}

export function addWorkforceNote(notes: WorkforceNoteReference[], next: WorkforceNoteReference): WorkforceNoteReference[] {
  if (!validWorkforceNotePath(next.path) || !/^[a-f0-9]{64}$/.test(next.sha256) ||
      !Number.isSafeInteger(next.bytes) || next.bytes < 1 || next.bytes > 4000 || notes.length >= 3 ||
      notes.some((note) => note.path.toLowerCase() === next.path.toLowerCase()) ||
      notes.reduce((sum, note) => sum + note.bytes, next.bytes) > 8000) throw new Error("Choose up to three distinct notes totalling 8,000 UTF-8 bytes.");
  return [...notes, next];
}
