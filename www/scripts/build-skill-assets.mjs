import { resolve } from "node:path";
import { publishWellKnownSkillsAssets } from "./lib/publish-well-known-skills.mjs";

const siteRoot = process.cwd();
const repoRoot = resolve(siteRoot, "..");
const outputDir = resolve(siteRoot, "dist");

await publishWellKnownSkillsAssets({
  repoRoot,
  outputDir,
});
