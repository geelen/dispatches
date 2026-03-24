# dispatches.dev

Astro 6 site and Cloudflare Worker for the `dispatches` project.

## What it does

- Renders a single animated landing page in `src/pages/index.astro`
- Reads the repository root `README.md` at build time and types it into the terminal panel
- Publishes a read-only dumb HTTP Git repository at the site root so `git clone https://dispatches.dev` and `git ls-remote https://dispatches.dev` can succeed
- Publishes `/.well-known/agent-skills/index.json` and `/.well-known/skills/index.json` plus skill files so the current public `skills` CLI can install from `npx skills add https://dispatches.dev`
- Deploys the build to Cloudflare Workers using `wrangler.jsonc`

## Commands

- `npm run dev` starts Astro locally
- `npm run build` produces `dist/`, then injects the published Git repository files and well-known skill assets
- `npm run preview` previews the static build locally
- `npm run preview:cloudflare` runs the built site through Wrangler locally
- `npm run deploy` builds and deploys to Cloudflare
- `npm test` runs the Node and Cloudflare Worker test suites

## README sourcing

The page reads `../README.md` during the Astro build. Any update to the project README is reflected on the site the next time `npm run build` or `npm run deploy` runs.

## Git endpoint

The deploy keeps the Astro site at `/`, but also publishes the repository as a dumb HTTP Git endpoint from the same origin. A postbuild step creates a sanitized bare repository snapshot, runs `git repack -ad` and `git update-server-info`, and copies the required Git files into `dist/`. A small Cloudflare Worker normalizes Git probe requests such as `/info/refs?service=git-upload-pack` and rejects unsupported push RPC paths.

## Skill endpoint

The current `skills` CLI does not treat a bare custom domain like `dispatches.dev` as a web URL. It parses that form as a local Git path, so the site cannot make `npx skills add dispatches.dev` work by itself. What the site can do, and now does, is publish the well-known skill manifest and files required for `npx skills add https://dispatches.dev`.

The build emits both `/.well-known/agent-skills/index.json` and `/.well-known/skills/index.json`, along with the skill files they reference. For this repository, that means the root `dispatches` skill is published with `SKILL.md` and `README.md`.
