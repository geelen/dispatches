import {
  copyFile,
  cp,
  lstat,
  mkdir,
  mkdtemp,
  readdir,
  readFile,
  readlink,
  rm,
  symlink,
  writeFile,
} from "node:fs/promises";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";
import { spawn } from "node:child_process";
import { publishWellKnownSkillsAssets } from "./publish-well-known-skills.mjs";

export const PUBLISHED_GIT_ROOT_ITEMS = [
  "HEAD",
  "config",
  "description",
  "info",
  "objects",
  "packed-refs",
  "refs",
];

const SNAPSHOT_AUTHOR_NAME = "dispatches.dev";
const SNAPSHOT_AUTHOR_EMAIL = "dispatches.dev@example.invalid";
const SNAPSHOT_COMMIT_MESSAGE = "chore: publish dispatches.dev snapshot";
const SAFE_BARE_CONFIG = `[core]
\trepositoryformatversion = 0
\tfilemode = true
\tbare = true
\tlogallrefupdates = true
`;
const SAFE_DESCRIPTION =
  "Public dumb HTTP Git repository for dispatches.dev.\n";

function parseRefLines(stdout) {
  return stdout
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

export async function runGit(args, options = {}) {
  const { cwd, env } = options;

  return await new Promise((resolve, reject) => {
    const child = spawn("git", args, {
      cwd,
      env: {
        ...process.env,
        ...env,
      },
      stdio: ["ignore", "pipe", "pipe"],
    });

    let stdout = "";
    let stderr = "";

    child.stdout.on("data", (chunk) => {
      stdout += chunk;
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk;
    });

    child.on("error", reject);
    child.on("close", (code) => {
      if (code === 0) {
        resolve({
          stdout: stdout.trimEnd(),
          stderr: stderr.trimEnd(),
        });
        return;
      }

      reject(
        new Error(
          `git ${args.join(" ")} failed with exit code ${code}\n${stderr.trim()}`,
        ),
      );
    });
  });
}

async function removeWorkingTreeContents(directory) {
  const entries = await readdir(directory, { withFileTypes: true });

  await Promise.all(
    entries
      .filter((entry) => entry.name !== ".git")
      .map((entry) =>
        rm(join(directory, entry.name), {
          recursive: true,
          force: true,
        }),
      ),
  );
}

async function listSnapshotFiles(repoRoot) {
  const { stdout } = await runGit(
    [
      "-C",
      repoRoot,
      "ls-files",
      "--cached",
      "--others",
      "--exclude-standard",
      "-z",
    ],
    { cwd: repoRoot },
  );

  return stdout.split("\0").filter(Boolean);
}

async function copySnapshotFile(sourceRoot, destinationRoot, relativePath) {
  const sourcePath = join(sourceRoot, relativePath);
  const destinationPath = join(destinationRoot, relativePath);

  let stats;

  try {
    stats = await lstat(sourcePath);
  } catch (error) {
    if (
      error &&
      typeof error === "object" &&
      "code" in error &&
      error.code === "ENOENT"
    ) {
      return;
    }

    throw error;
  }

  await mkdir(dirname(destinationPath), { recursive: true });

  if (stats.isSymbolicLink()) {
    const target = await readlink(sourcePath);
    await symlink(target, destinationPath);
    return;
  }

  await copyFile(sourcePath, destinationPath);
}

async function applyWorkingTreeSnapshot(repoRoot, snapshotRoot) {
  const files = await listSnapshotFiles(repoRoot);

  await Promise.all(
    files.map((relativePath) =>
      copySnapshotFile(repoRoot, snapshotRoot, relativePath),
    ),
  );
}

async function writeSafeBareMetadata(bareDir) {
  await writeFile(join(bareDir, "config"), SAFE_BARE_CONFIG, "utf8");
  await writeFile(join(bareDir, "description"), SAFE_DESCRIPTION, "utf8");
}

async function deleteNonPrimaryHeads(gitDirectory, branchName) {
  const { stdout: heads } = await runGit(
    [
      `--git-dir=${gitDirectory}`,
      "for-each-ref",
      "--format=%(refname)",
      "refs/heads",
    ],
    { cwd: gitDirectory },
  );

  for (const ref of parseRefLines(heads)) {
    if (ref === `refs/heads/${branchName}`) {
      continue;
    }

    await runGit([`--git-dir=${gitDirectory}`, "update-ref", "-d", ref], {
      cwd: gitDirectory,
    });
  }
}

async function createSnapshotClone(repoRoot, branchName) {
  const tempDir = await mkdtemp(join(tmpdir(), "dispatches-git-http-"));
  const snapshotRoot = join(tempDir, "snapshot");

  await runGit(["clone", "--quiet", "--no-local", repoRoot, snapshotRoot], {
    cwd: repoRoot,
  });
  await runGit(["-C", snapshotRoot, "checkout", "-B", branchName], {
    cwd: snapshotRoot,
  });

  await removeWorkingTreeContents(snapshotRoot);
  await applyWorkingTreeSnapshot(repoRoot, snapshotRoot);

  await runGit(
    ["-C", snapshotRoot, "config", "user.name", SNAPSHOT_AUTHOR_NAME],
    { cwd: snapshotRoot },
  );
  await runGit(
    ["-C", snapshotRoot, "config", "user.email", SNAPSHOT_AUTHOR_EMAIL],
    { cwd: snapshotRoot },
  );
  await runGit(["-C", snapshotRoot, "add", "-A"], { cwd: snapshotRoot });

  const { stdout } = await runGit(["-C", snapshotRoot, "status", "--short"], {
    cwd: snapshotRoot,
  });

  if (stdout.trim().length > 0) {
    await runGit(
      ["-C", snapshotRoot, "commit", "-m", SNAPSHOT_COMMIT_MESSAGE],
      { cwd: snapshotRoot },
    );
  }

  const { stdout: localHeads } = await runGit(
    ["-C", snapshotRoot, "for-each-ref", "--format=%(refname)", "refs/heads"],
    { cwd: snapshotRoot },
  );

  for (const ref of parseRefLines(localHeads)) {
    if (ref === `refs/heads/${branchName}`) {
      continue;
    }

    await runGit(
      ["-C", snapshotRoot, "branch", "-D", ref.replace("refs/heads/", "")],
      { cwd: snapshotRoot },
    );
  }

  return { tempDir, snapshotRoot };
}

export async function createPublishedGitRepository({
  repoRoot,
  branchName = "main",
}) {
  const { tempDir, snapshotRoot } = await createSnapshotClone(
    repoRoot,
    branchName,
  );
  const bareDir = join(tempDir, "published.git");

  await runGit(["clone", "--quiet", "--bare", snapshotRoot, bareDir], {
    cwd: snapshotRoot,
  });
  await deleteNonPrimaryHeads(bareDir, branchName);
  await runGit(
    [`--git-dir=${bareDir}`, "symbolic-ref", "HEAD", `refs/heads/${branchName}`],
    { cwd: bareDir },
  );
  await runGit([`--git-dir=${bareDir}`, "repack", "-ad"], { cwd: bareDir });
  await runGit([`--git-dir=${bareDir}`, "update-server-info"], { cwd: bareDir });
  await writeSafeBareMetadata(bareDir);

  return {
    tempDir,
    snapshotRoot,
    bareDir,
  };
}

export async function clearPublishedGitAssets(outputDir) {
  await Promise.all(
    PUBLISHED_GIT_ROOT_ITEMS.map((item) =>
      rm(join(outputDir, item), {
        recursive: true,
        force: true,
      }),
    ),
  );
}

export async function publishGitHttpAssets({
  repoRoot,
  outputDir,
  branchName = "main",
}) {
  await mkdir(outputDir, { recursive: true });
  await clearPublishedGitAssets(outputDir);

  const { tempDir, snapshotRoot, bareDir } = await createPublishedGitRepository({
    repoRoot,
    branchName,
  });

  try {
    for (const item of PUBLISHED_GIT_ROOT_ITEMS) {
      const sourcePath = join(bareDir, item);
      const destinationPath = join(outputDir, item);

      try {
        const stats = await lstat(sourcePath);

        if (stats.isDirectory()) {
          await cp(sourcePath, destinationPath, {
            recursive: true,
            force: true,
          });
        } else {
          await mkdir(dirname(destinationPath), { recursive: true });
          await copyFile(sourcePath, destinationPath);
        }
      } catch (error) {
        if (
          error &&
          typeof error === "object" &&
          "code" in error &&
          error.code === "ENOENT"
        ) {
          continue;
        }

        throw error;
      }
    }

    await publishWellKnownSkillsAssets({
      repoRoot: snapshotRoot,
      outputDir,
    });
  } finally {
    await rm(tempDir, { recursive: true, force: true });
  }
}

export async function readPublishedPackNames(gitDir) {
  const packsFile = await readFile(join(gitDir, "objects/info/packs"), "utf8");

  return packsFile
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => line.replace(/^P\s+/, "").replace(/\.pack$/, ""));
}
