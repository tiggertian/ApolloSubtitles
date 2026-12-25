# ApolloSubtitles website

A Vite-built landing page (`site/` is the Vite root, `vite.config.js` is at the
repo root). It links the Download button straight to the newest release DMG
(resolved client-side from the GitHub API, with the releases page as a
fallback).

## Local dev
```bash
npm install
npm run dev        # http://localhost:5173
npm run build      # outputs to site/dist/
npm run preview    # serve the production build
```

## Editing pages

The English and Chinese homepages (`site/index.html`, `site/zh/index.html`)
share their header and footer from `site/_partials/`. Include one with:

```html
<!-- @include header brand-aria="..." nav-aria="..." -->
```

`vite.config.js` expands these comments during dev and build: the partial's
`{{token}}` placeholders are filled from the include's attributes, and
includes can nest.

## Deploy to GitHub Pages

`vite.config.js` sets `base: "./"`, so the built assets use relative URLs and
work at the project subpath `https://tiggertian.github.io/apollosubtitles/`.

One-time setup: repo **Settings → Pages → Build and deployment → Source:
GitHub Actions**. After that, `.github/workflows/pages.yml` builds the site
and deploys `site/dist/` on every push to `main` that touches the site
(configurable via the workflow's `paths` filter), or run the workflow
manually from the Actions tab.

The macOS app is unaffected: its packaging builds into the repo-root `dist/`
and `.github/workflows/release.yml`, while the site builds into `site/dist/`.

The download button needs the GitHub API; offline it just falls back to the
releases page.
