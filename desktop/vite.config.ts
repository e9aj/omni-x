import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

/** Keep recovered-screen preparation out of the accessible-input startup graph. */
function checkDeferredScreenPreparation(): Plugin {
  return {
    name: "check-deferred-screen-preparation",
    apply: "build",
    generateBundle(_options, bundle) {
      const visited = new Set<string>();
      const visit = (file: string) => {
        if (visited.has(file)) return;
        visited.add(file);
        const chunk = bundle[file];
        if (!chunk || chunk.type !== "chunk") return;
        for (const id of Object.keys(chunk.modules)) {
          if (/\/screen-recovered-(?:draft|chat)\.ts$/.test(id.replace(/\\/g, "/"))) {
            this.error("Recovered Screen preparation must remain deferred from startup.");
          }
        }
        for (const dependency of chunk.imports) visit(dependency);
      };
      for (const chunk of Object.values(bundle)) {
        if (chunk.type === "chunk" && chunk.isEntry) visit(chunk.fileName);
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), checkDeferredScreenPreparation()],
  build: { manifest: true },
});
