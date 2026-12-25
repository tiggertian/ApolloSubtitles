import { defineConfig } from "vite";
import { fileURLToPath } from "node:url";

// The project workspace is a typed, modular frontend built into the Python
// package's static assets. `npm run build:workspace` writes
// apollosubtitles/ui/static/workspace/.
export default defineConfig({
  root: fileURLToPath(new URL("./apollosubtitles/ui/workspace", import.meta.url)),
  base: "/static/workspace/",
  build: {
    outDir: fileURLToPath(new URL("./apollosubtitles/ui/static/workspace", import.meta.url)),
    emptyOutDir: true,
    target: "es2020",
    rollupOptions: {
      input: fileURLToPath(new URL("./apollosubtitles/ui/workspace/index.html", import.meta.url)),
    },
  },
});
