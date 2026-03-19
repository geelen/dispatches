#!/usr/bin/env node

const fs = require("node:fs");
const path = require("node:path");

const packageRoot = path.resolve(__dirname, "..");
const skillRoot = packageRoot;
const requiredFiles = [
  "SKILL.md",
  path.join("agents", "openai.yaml"),
];

function fail(message) {
  console.error(`dispatches: ${message}`);
  process.exit(1);
}

function usage() {
  console.log(`Usage:
  dispatches verify
  dispatches export <target-directory> [--force]
  dispatches path

Commands:
  verify    Validate the packaged skill files.
  export    Copy the skill files into a target directory.
  path      Print the packaged skill directory path.
`);
}

function readText(relativePath) {
  return fs.readFileSync(path.join(skillRoot, relativePath), "utf8");
}

function verify() {
  for (const relativePath of requiredFiles) {
    const absolutePath = path.join(skillRoot, relativePath);
    if (!fs.existsSync(absolutePath)) {
      fail(`missing required file: ${relativePath}`);
    }
  }

  const skill = readText("SKILL.md");
  const frontmatterMatch = skill.match(/^---\n([\s\S]*?)\n---\n/);
  if (!frontmatterMatch) {
    fail("SKILL.md is missing valid YAML frontmatter");
  }

  const frontmatter = frontmatterMatch[1];
  if (!/(^|\n)name:\s*dispatches\s*(\n|$)/.test(frontmatter)) {
    fail("SKILL.md frontmatter name must be 'dispatches'");
  }
  if (!/(^|\n)description:\s*.+(\n|$)/.test(frontmatter)) {
    fail("SKILL.md frontmatter must include a description");
  }

  const agentMetadata = readText(path.join("agents", "openai.yaml"));
  if (!/display_name:\s*"Dispatches"/.test(agentMetadata)) {
    fail("agents/openai.yaml is missing the Dispatches display_name");
  }
  if (!/\$dispatches/.test(agentMetadata)) {
    fail("agents/openai.yaml default_prompt must mention $dispatches");
  }

  console.log("dispatches skill package is valid");
}

function copyDirectory(sourceDir, targetDir) {
  fs.mkdirSync(targetDir, { recursive: true });

  for (const entry of fs.readdirSync(sourceDir, { withFileTypes: true })) {
    const sourcePath = path.join(sourceDir, entry.name);
    const targetPath = path.join(targetDir, entry.name);

    if (entry.isDirectory()) {
      copyDirectory(sourcePath, targetPath);
      continue;
    }

    fs.copyFileSync(sourcePath, targetPath);
  }
}

function exportSkill(targetDirectory, force) {
  if (!targetDirectory) {
    fail("export requires a target directory");
  }

  const destination = path.resolve(process.cwd(), targetDirectory);

  if (fs.existsSync(destination)) {
    const contents = fs.readdirSync(destination);
    if (contents.length > 0 && !force) {
      fail(`target directory is not empty: ${destination} (use --force to overwrite)`);
    }
  } else {
    fs.mkdirSync(destination, { recursive: true });
  }

  fs.copyFileSync(
    path.join(skillRoot, "SKILL.md"),
    path.join(destination, "SKILL.md"),
  );
  copyDirectory(
    path.join(skillRoot, "agents"),
    path.join(destination, "agents"),
  );

  console.log(destination);
}

const [command, ...args] = process.argv.slice(2);

if (!command || command === "--help" || command === "-h" || command === "help") {
  usage();
  process.exit(0);
}

if (command === "verify") {
  verify();
  process.exit(0);
}

if (command === "path") {
  console.log(skillRoot);
  process.exit(0);
}

if (command === "export") {
  const targetDirectory = args.find((arg) => !arg.startsWith("-"));
  const force = args.includes("--force");
  exportSkill(targetDirectory, force);
  process.exit(0);
}

fail(`unknown command: ${command}`);
