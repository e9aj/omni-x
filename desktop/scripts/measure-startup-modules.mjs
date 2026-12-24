import { relative, resolve, sep } from "node:path";
import { pathToFileURL } from "node:url";

/** Summarise rendered module lengths in the entry's static chunk graph. */
export function summariseStartupModules(bundle, root) {
  const entries = Object.values(bundle).filter(chunk => chunk.type === "chunk" && chunk.isEntry);
  if (entries.length !== 1) throw new Error("Expected one production entry.");
  const seen = new Set(), modules = new Map();
  function visit(file) {
    if (seen.has(file)) return;
    const chunk = bundle[file];
    if (!chunk || chunk.type !== "chunk") throw new Error("Missing static production chunk.");
    seen.add(file);
    for (const [id, module] of Object.entries(chunk.modules)) {
      const path = id.startsWith("\0") ? "virtual" : relative(root, id.split("?")[0]).split(sep).join("/");
      const name = path.startsWith("../") || path.includes(":") ? "external" : path;
      modules.set(name, (modules.get(name) ?? 0) + module.renderedLength);
    }
    for (const dependency of chunk.imports) visit(dependency);
  }
  visit(entries[0].fileName);
  const ranked = [...modules].map(([name, rendered_characters]) => ({ name, rendered_characters }))
    .sort((a, b) => b.rendered_characters - a.rendered_characters || a.name.localeCompare(b.name));
  return { static_chunks: seen.size, rendered_characters: ranked.reduce((sum, row) => sum + row.rendered_characters, 0),
    largest_modules: ranked.slice(0, 35), scope: "Bundler-rendered JavaScript character counts before final minification. Excludes WebView2 and runtime timing." };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const { build } = await import("vite");
  let report;
  await build({ logLevel: "silent", build: { write: false }, plugins: [{ name: "startup-module-report",
    generateBundle(_options, bundle) { report = summariseStartupModules(bundle, process.cwd()); },
  }] });
  if (!report) throw new Error("Production module report unavailable.");
  console.log(JSON.stringify(report, null, 2));
}
