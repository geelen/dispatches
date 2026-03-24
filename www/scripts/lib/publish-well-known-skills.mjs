import { mkdir, readdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import { dirname, join, relative, sep } from "node:path";

const ROOT_SKILL_SUPPORT_ENTRIES = ["README.md", "references", "examples", "assets"];
export const WELL_KNOWN_SKILL_ROOTS = [
  join(".well-known", "agent-skills"),
  join(".well-known", "skills"),
];

async function pathExists(pathname) {
  try {
    await stat(pathname);
    return true;
  } catch (error) {
    if (
      error &&
      typeof error === "object" &&
      "code" in error &&
      error.code === "ENOENT"
    ) {
      return false;
    }

    throw error;
  }
}

function toPosixPath(pathname) {
  return pathname.split(sep).join("/");
}

function parseSkillFrontmatter(sourcePath, contents) {
  const frontmatterMatch = contents.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);

  if (!frontmatterMatch) {
    throw new Error(`Expected YAML frontmatter in ${sourcePath}.`);
  }

  let name = null;
  let description = null;

  for (const line of frontmatterMatch[1].split(/\r?\n/)) {
    const entryMatch = line.match(/^([A-Za-z0-9_-]+):\s*(.+)$/);

    if (!entryMatch) {
      continue;
    }

    const [, key, rawValue] = entryMatch;
    const value = rawValue.trim().replace(/^["']|["']$/g, "");

    if (key === "name") {
      name = value;
      continue;
    }

    if (key === "description") {
      description = value;
    }
  }

  if (!name || !description) {
    throw new Error(
      `Expected ${sourcePath} frontmatter to include both name and description.`,
    );
  }

  return {
    name,
    description,
  };
}

async function listVisibleFiles(rootDir, currentDir = rootDir) {
  const entries = await readdir(currentDir, { withFileTypes: true });
  const files = [];

  for (const entry of entries.sort((left, right) => left.name.localeCompare(right.name))) {
    if (entry.name.startsWith(".")) {
      continue;
    }

    const entryPath = join(currentDir, entry.name);

    if (entry.isDirectory()) {
      files.push(...(await listVisibleFiles(rootDir, entryPath)));
      continue;
    }

    if (!entry.isFile()) {
      continue;
    }

    files.push(toPosixPath(relative(rootDir, entryPath)));
  }

  return files;
}

async function collectRootSkillFiles(repoRoot) {
  const files = new Set(["SKILL.md"]);

  for (const entry of ROOT_SKILL_SUPPORT_ENTRIES) {
    const entryPath = join(repoRoot, entry);

    if (!(await pathExists(entryPath))) {
      continue;
    }

    const entryStats = await stat(entryPath);

    if (entryStats.isDirectory()) {
      for (const relativePath of await listVisibleFiles(repoRoot, entryPath)) {
        files.add(relativePath);
      }
      continue;
    }

    files.add(toPosixPath(entry));
  }

  return [...files].sort((left, right) => left.localeCompare(right));
}

async function findNestedSkillDirectories(skillsRoot) {
  if (!(await pathExists(skillsRoot))) {
    return [];
  }

  const directories = [];

  async function walk(directory) {
    if (await pathExists(join(directory, "SKILL.md"))) {
      directories.push(directory);
      return;
    }

    const entries = await readdir(directory, { withFileTypes: true });

    for (const entry of entries.sort((left, right) => left.name.localeCompare(right.name))) {
      if (!entry.isDirectory() || entry.name.startsWith(".")) {
        continue;
      }

      await walk(join(directory, entry.name));
    }
  }

  await walk(skillsRoot);

  return directories;
}

async function readSkillFiles(baseDir, filePaths) {
  const files = new Map();

  for (const relativePath of filePaths) {
    files.set(
      relativePath,
      await readFile(join(baseDir, relativePath), "utf8"),
    );
  }

  return files;
}

export async function discoverPublishedSkills(repoRoot) {
  const discovered = [];
  const skillNames = new Set();

  if (await pathExists(join(repoRoot, "SKILL.md"))) {
    const skillMarkdown = await readFile(join(repoRoot, "SKILL.md"), "utf8");
    const metadata = parseSkillFrontmatter("SKILL.md", skillMarkdown);
    const filePaths = await collectRootSkillFiles(repoRoot);

    discovered.push({
      ...metadata,
      baseDir: repoRoot,
      filePaths,
      files: await readSkillFiles(repoRoot, filePaths),
    });
    skillNames.add(metadata.name);
  }

  for (const skillDir of await findNestedSkillDirectories(join(repoRoot, "skills"))) {
    const skillMarkdown = await readFile(join(skillDir, "SKILL.md"), "utf8");
    const metadata = parseSkillFrontmatter(
      toPosixPath(relative(repoRoot, join(skillDir, "SKILL.md"))),
      skillMarkdown,
    );

    if (skillNames.has(metadata.name)) {
      throw new Error(
        `Duplicate published skill name "${metadata.name}" in ${skillDir}.`,
      );
    }

    const filePaths = await listVisibleFiles(skillDir);

    discovered.push({
      ...metadata,
      baseDir: skillDir,
      filePaths,
      files: await readSkillFiles(skillDir, filePaths),
    });
    skillNames.add(metadata.name);
  }

  return discovered.sort((left, right) => left.name.localeCompare(right.name));
}

export async function clearPublishedWellKnownAssets(outputDir) {
  await rm(join(outputDir, ".well-known"), {
    recursive: true,
    force: true,
  });
}

export async function publishWellKnownSkillsAssets({ repoRoot, outputDir }) {
  const skills = await discoverPublishedSkills(repoRoot);

  await clearPublishedWellKnownAssets(outputDir);

  if (skills.length === 0) {
    return skills;
  }

  const manifest = JSON.stringify(
    {
      skills: skills.map(({ name, description, filePaths }) => ({
        name,
        description,
        files: [...filePaths],
      })),
    },
    null,
    2,
  ) + "\n";

  for (const skillRoot of WELL_KNOWN_SKILL_ROOTS) {
    const baseDir = join(outputDir, skillRoot);

    await mkdir(baseDir, { recursive: true });
    await writeFile(join(baseDir, "index.json"), manifest, "utf8");

    for (const skill of skills) {
      for (const [relativePath, contents] of skill.files) {
        const destinationPath = join(baseDir, skill.name, relativePath);

        await mkdir(dirname(destinationPath), { recursive: true });
        await writeFile(destinationPath, contents, "utf8");
      }
    }
  }

  return skills;
}
