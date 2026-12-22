import { defineConfig } from "vite";

// The landing page lives in site/ and builds to site/dist/.
// (The repo-root dist/ is reserved for the macOS app packaging.)
// base "./" keeps asset URLs relative so the build works both locally and
// under the GitHub Pages project subpath (/script2subs/).
export default defineConfig({
  root: "site",
  base: "./",
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
