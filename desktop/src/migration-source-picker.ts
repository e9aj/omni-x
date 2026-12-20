/** Validate the native picker's relative result before changing a review. */
export function validMigrationSourcePath(path: unknown, kind: "conversation" | "markdown"): path is string {
  if (typeof path !== "string" || !path || path.length > 400 ||
      /[\\:\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/u.test(path)) return false;
  const segments = path.split("/");
  if (segments.some(part => !part || part === "." || part === ".." || /[. ]$/u.test(part))) return false;
  return kind === "markdown" ? /\.md$/iu.test(path) : /\.(?:json|zip)$/iu.test(path);
}
