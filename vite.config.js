import { defineConfig } from "vite";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";

const PARTIALS_DIR = fileURLToPath(new URL("./site/_partials/", import.meta.url));

// Zero-dependency HTML partials. In a page, write
//   <!-- @include header brand-aria="..." nav-aria="..." -->
// and the named file from site/_partials/ is inlined with its {{token}}
// placeholders replaced by the attribute values. Includes may nest.
function expandIncludes(html) {
  return html.replace(/<!--\s*@include\s+([\w-]+)([\s\S]*?)-->/g, function (match, name, attrText) {
    var params = {};
    attrText.replace(/([\w-]+)="([^"]*)"/g, function (m, key, value) {
      params[key] = value;
      return "";
    });
    var partial = readFileSync(PARTIALS_DIR + name + ".html", "utf8");
    partial = partial.replace(/\{\{([\w-]+)\}\}/g, function (m, key) {
      if (!(key in params)) {
        throw new Error("Missing partial param \"" + key + "\" for site/_partials/" + name + ".html");
      }
      return params[key];
    });
    return expandIncludes(partial);
  });
}

const htmlPartials = {
  name: "html-partials",
  transformIndexHtml: {
    order: "pre",
    handler: expandIncludes,
  },
};

// The landing page lives in site/ and builds to site/dist/.
// (The repo-root dist/ is reserved for the macOS app packaging.)
// base "./" keeps asset URLs relative so the build works both locally and
// under the GitHub Pages project subpath (/apollosubtitles/).
export default defineConfig({
  root: "site",
  base: "./",
  plugins: [htmlPartials],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    rollupOptions: {
      input: {
        en: fileURLToPath(new URL("./site/index.html", import.meta.url)),
        zh: fileURLToPath(new URL("./site/zh/index.html", import.meta.url)),
      },
    },
  },
});
