import { build } from "vite";
import { gzipSync } from "node:zlib";

// Build without writing output. Count the complete static JavaScript graph.
const { output } = await build({ logLevel: "silent", build: { write: false } });
const chunks = new Map(output.filter(item => item.type === "chunk").map(item => [item.fileName, item]));
const entry = [...chunks.values()].find(item => item.isEntry);
if (!entry) throw new Error("Production entry is missing");
const initial = new Set();
function visit(chunk) {
  if (!chunk || initial.has(chunk.fileName)) return;
  initial.add(chunk.fileName);
  for (const name of chunk.imports) visit(chunks.get(name));
}
visit(entry);
let bytes = 0, gzip = 0, migrationRecoveryInitial = false, workflowPanelInitial = false, voicePanelInitial = false;
for (const name of initial) {
  const chunk = chunks.get(name);
  bytes += Buffer.byteLength(chunk.code);
  gzip += gzipSync(chunk.code, { level: 9 }).length;
  migrationRecoveryInitial ||= Object.keys(chunk.modules).some(id => /[/\\]migration-recovery\.ts$/u.test(id));
  workflowPanelInitial ||= Object.keys(chunk.modules).some(id => /[/\\]WorkflowPanel\.tsx$/u.test(id));
  voicePanelInitial ||= Object.keys(chunk.modules).some(id => /[/\\]VoicePanel\.tsx$/u.test(id));
}
console.log(JSON.stringify({ initialJsBytes: bytes, initialJsGzip9Bytes: gzip, initialChunks: initial.size,
  migrationRecoveryInitial, workflowPanelInitial, voicePanelInitial, scope: "Production JavaScript only; excludes WebView and runtime timing." }, null, 2));
if (migrationRecoveryInitial && process.argv.includes("--require-deferred")) {
  throw new Error("Migration recovery must remain outside the initial static graph");
}
if (workflowPanelInitial && process.argv.includes("--require-workflow-deferred")) {
  throw new Error("The workflow panel must remain outside the initial static graph");
}
if (voicePanelInitial && process.argv.includes("--require-voice-deferred")) {
  throw new Error("The voice panel must remain outside the initial static graph");
}
