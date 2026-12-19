import { build } from "vite";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";

// Compare selected source files from a commit with the working tree while
// keeping all other inputs identical. This measures assets, never launch time.
const [revision, ...files] = process.argv.slice(2);
if (!/^[a-f0-9]{7,40}$/i.test(revision ?? "") || !files.length ||
    files.some(file => !/^src\/[\w/-]+\.tsx?$/.test(file) || file.includes(".."))) {
  throw new Error("Pass a commit SHA and source paths relative to desktop.");
}
const root = execFileSync("git", ["rev-parse", "--show-toplevel"], { encoding: "utf8" }).trim();
const originals = new Map(files.map(file => [
  resolve(file).replaceAll("\\", "/"),
  execFileSync("git", ["show", `${revision}:desktop/${file}`], { cwd: root, encoding: "utf8" }),
]));
const temporary = mkdtempSync(join(tmpdir(), "omnix-assets-"));
try {
  for (const variant of ["baseline", "working"]) {
    const plugins = variant === "baseline" ? [{
      name: "selected-baseline-sources",
      enforce: "pre",
      transform(_code, id) { return originals.get(id.replaceAll("\\", "/")) ?? null; },
    }] : [];
    await build({ logLevel: "silent", plugins,
      build: { outDir: join(temporary, variant), emptyOutDir: true, manifest: true } });
  }
  const measure = variant => {
    const report = JSON.parse(execFileSync(process.execPath,
      ["scripts/measure-startup-assets.mjs", join(temporary, variant)], { encoding: "utf8" }));
    return { bytes: report.initial.bytes, gzip_bytes: report.initial.gzip_bytes };
  };
  console.log(JSON.stringify({ revision, files, baseline: measure("baseline"), working: measure("working"),
    scope: "Initial production JavaScript and CSS only. This does not measure startup time." }, null, 2));
} finally {
  if (dirname(temporary) !== resolve(tmpdir()) || !basename(temporary).startsWith("omnix-assets-")) {
    throw new Error("Unexpected temporary directory");
  }
  rmSync(temporary, { recursive: true, force: true });
}
