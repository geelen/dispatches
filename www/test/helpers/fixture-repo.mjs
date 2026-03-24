import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import {
  createPublishedGitRepository,
  publishGitHttpAssets,
  runGit,
} from "../../scripts/lib/publish-git-http-assets.mjs";

export const FIXTURE_SKILL_NAME = "hello-world";
export const FIXTURE_ROOT_SKILL_NAME = "fixture-root";

async function writeFixtureFiles(repoRoot) {
  await mkdir(join(repoRoot, "references"), {
    recursive: true,
  });
  await mkdir(join(repoRoot, "skills", FIXTURE_SKILL_NAME), {
    recursive: true,
  });

  await writeFile(
    join(repoRoot, "README.md"),
    "# fixture-skills\n\nSmall repository used to test dumb HTTP Git publishing.\n",
    "utf8",
  );
  await writeFile(
    join(repoRoot, "SKILL.md"),
    `---
name: ${FIXTURE_ROOT_SKILL_NAME}
description: Demonstrates publishing a root-level skill over a well-known endpoint.
---

# Fixture Root

Use this skill to test root-level skill publication.
`,
    "utf8",
  );
  await writeFile(
    join(repoRoot, "references", "usage.md"),
    "# Usage\n\nThis reference file is published with the root-level fixture skill.\n",
    "utf8",
  );
  await writeFile(
    join(repoRoot, "skills", FIXTURE_SKILL_NAME, "SKILL.md"),
    `---
name: ${FIXTURE_SKILL_NAME}
description: Demonstrates a minimal published skill.
---

# Hello World

Use this skill for smoke-testing skills installation.
`,
    "utf8",
  );
  await writeFile(
    join(repoRoot, "skills", FIXTURE_SKILL_NAME, "examples.md"),
    "# Examples\n\nStart with the simplest possible instruction set.\n",
    "utf8",
  );
}

export async function createFixtureSourceRepository() {
  const tempDir = await mkdtemp(join(tmpdir(), "dispatches-fixture-source-"));
  const repoRoot = join(tempDir, "repo");

  await mkdir(repoRoot, { recursive: true });
  await writeFixtureFiles(repoRoot);

  await runGit(["init", "--initial-branch=main"], { cwd: repoRoot });
  await runGit(["config", "user.name", "dispatches-tests"], { cwd: repoRoot });
  await runGit(["config", "user.email", "dispatches-tests@example.invalid"], {
    cwd: repoRoot,
  });

  await runGit(["add", "README.md", "SKILL.md", "references"], { cwd: repoRoot });
  await runGit(["commit", "-m", "chore: initialize fixture"], { cwd: repoRoot });

  await runGit(["add", "skills"], { cwd: repoRoot });
  await runGit(["commit", "-m", "feat: add hello-world skill"], {
    cwd: repoRoot,
  });
  await runGit(["tag", "v1.0.0"], { cwd: repoRoot });

  await writeFile(
    join(repoRoot, "skills", FIXTURE_SKILL_NAME, "examples.md"),
    "# Examples\n\nStart with the simplest possible instruction set.\n\n- hello-world\n- smoke-test\n",
    "utf8",
  );
  await runGit(["add", "skills/hello-world/examples.md"], { cwd: repoRoot });
  await runGit(["commit", "-m", "docs: expand fixture examples"], {
    cwd: repoRoot,
  });

  return {
    tempDir,
    repoRoot,
    async cleanup() {
      await rm(tempDir, { recursive: true, force: true });
    },
  };
}

export async function createPublishedFixtureAssets() {
  const fixture = await createFixtureSourceRepository();
  const assetsDir = join(fixture.tempDir, "assets");

  await mkdir(assetsDir, { recursive: true });
  await writeFile(
    join(assetsDir, "index.html"),
    "<!doctype html><title>dispatches fixture</title><h1>dispatches fixture</h1>",
    "utf8",
  );

  await publishGitHttpAssets({
    repoRoot: fixture.repoRoot,
    outputDir: assetsDir,
  });

  return {
    ...fixture,
    assetsDir,
  };
}

export async function createPublishedFixtureRepository() {
  const fixture = await createFixtureSourceRepository();
  const published = await createPublishedGitRepository({
    repoRoot: fixture.repoRoot,
  });

  return {
    ...fixture,
    bareDir: published.bareDir,
    snapshotRoot: published.snapshotRoot,
    async cleanup() {
      await rm(published.tempDir, { recursive: true, force: true });
      await fixture.cleanup();
    },
  };
}
