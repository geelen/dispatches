# dispatches.dev

Astro 6 site for the `dispatches` project.

## What it does

- Renders a single animated landing page in `src/pages/index.astro`
- Reads the repository root `README.md` at build time and types it into the terminal panel
- Deploys the static build to Cloudflare Workers using `wrangler.jsonc`

## Commands

- `npm run dev` starts Astro locally
- `npm run build` produces `dist/`
- `npm run preview` previews the static build locally
- `npm run preview:cloudflare` runs the built site through Wrangler locally
- `npm run deploy` builds and deploys to Cloudflare

## README sourcing

The page reads `../README.md` during the Astro build. Any update to the project README is reflected on the site the next time `npm run build` or `npm run deploy` runs.
