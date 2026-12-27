import fs from "node:fs";
import path from "node:path";

const stylesheet = fs.readFileSync(path.join(process.cwd(), "src", "styles.css"), "utf8");
const required = [
  ["app shell uses three layout tracks", /\.app-shell\s*\{[\s\S]*?display:\s*grid;[\s\S]*?grid-template-columns:\s*var\(--sidebar-width[^;]+\)\s+minmax\(0,\s*1fr\)\s+var\(--context-width/],
  ["resize handle is out of grid flow", /\.sidebar-resize-handle\s*\{[\s\S]*?position:\s*absolute;[\s\S]*?left:\s*calc\(var\(--sidebar-width/],
  ["workspace can shrink without overflowing", /\.workspace\s*\{[\s\S]*?min-width:\s*0;[\s\S]*?overflow-y:\s*auto;/],
  ["context panel can shrink without forcing a track", /\.context-panel\s*\{[\s\S]*?min-width:\s*0;/],
];
const failures = required.filter(([, pattern]) => !pattern.test(stylesheet)).map(([label]) => label);
if (failures.length) {
  console.error(`Layout contract failed: ${failures.join(", ")}`);
  process.exit(1);
}
console.log("Layout contract passed: shell tracks, resize handle and overflow constraints are present.");
