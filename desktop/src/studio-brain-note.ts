/** Read only an explicitly selected, relative Brain Markdown note. */
export function validStudioBrainPath(path: string): boolean {
  return typeof path === "string" && path === path.trim() && path.length > 0 && path.length <= 400 &&
    path.toLowerCase().endsWith(".md") && !/[\\<>:"|?*\u0000-\u001f\u007f]/u.test(path) &&
    !["attachments", ".history"].includes(path.split("/")[0].toLowerCase()) &&
    path.split("/").every((part) => !!part && part !== "." && part !== ".." && !/[. ]$/u.test(part) &&
      !/^(con|prn|aux|nul|conin\$|conout\$|com[1-9¹²³]|lpt[1-9¹²³])$/iu.test(part.split(".")[0]));
}

export async function readStudioBrainNote(path: string, read: (path: string) => Promise<unknown>, maxLength: number,
  isCurrent: () => boolean): Promise<string> {
  if (!validStudioBrainPath(path)) throw new Error("Enter a valid relative Brain Markdown path.");
  if (!isCurrent()) throw new Error("The selected path changed. Check it again.");
  const value = await read(path);
  if (!isCurrent()) throw new Error("The selected path changed. Check it again.");
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("The Brain note could not be verified.");
  const note = value as Record<string, unknown>;
  if (note.path !== path || typeof note.content !== "string" || note.content.length > maxLength) {
    throw new Error("The Brain note could not be verified.");
  }
  return note.content;
}
