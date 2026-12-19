/** Validate unique portable Brain paths before performing any reads or writes. */
export function validateMigrationDestinations(paths: string[]): void {
  const keys = paths.map((path) => path.normalize("NFC").toLocaleLowerCase("en-US"));
  const validPath = (path: string) => path.length > 0 && path.length <= 400 && path === path.trim() &&
    path.toLowerCase().endsWith(".md") && !/[\\<>:"|?*\u0000-\u001f\u007f]/u.test(path) &&
    path.split("/").every((part) => !!part && part !== "." && part !== ".." && !/[. ]$/u.test(part) &&
      !/^(con|prn|aux|nul|conin\$|conout\$|com[1-9¹²³]|lpt[1-9¹²³])$/iu.test(part.split(".")[0])) &&
    !["attachments", ".history"].includes(path.split("/")[0].toLocaleLowerCase("en-US"));
  if (!paths.length || paths.length > 10 || paths.some((path) => !validPath(path)) ||
      new Set(keys).size !== paths.length) throw new Error("Choose unique valid Brain destinations before importing.");
}

/** Read-only, fail-closed preflight. Create-only writes still enforce no overwrite. */
export async function requireMissingMigrationDestinations(
  paths: string[], readNote: (path: string) => Promise<unknown>,
): Promise<void> {
  validateMigrationDestinations(paths);
  for (const path of paths) {
    try {
      await readNote(path);
    } catch (error) {
      if (error === "Brain note not found" || (error instanceof Error && error.message === "Brain note not found")) continue;
      throw new Error("A destination could not be checked. No import was attempted.");
    }
    throw new Error(`A Brain note already exists at ${path}. Choose a new destination. No import was attempted.`);
  }
}
