import { resolve } from "node:path";
import { publishGitHttpAssets } from "./lib/publish-git-http-assets.mjs";

const siteRoot = process.cwd();
const repoRoot = resolve(siteRoot, "..");
const outputDir = resolve(siteRoot, "dist");

await publishGitHttpAssets({
  repoRoot,
  outputDir,
});
