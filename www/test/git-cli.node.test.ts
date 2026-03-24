import { mkdtemp, readFile, rm } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { afterEach, describe, expect, it } from "vitest";
import {
  FIXTURE_ROOT_SKILL_NAME,
  FIXTURE_SKILL_NAME,
  createPublishedFixtureAssets,
} from "./helpers/fixture-repo.mjs";
import { startLocalWorkerServer } from "./helpers/local-worker-server.mjs";
import { runGit } from "../scripts/lib/publish-git-http-assets.mjs";

const skillsCliPath = join(process.cwd(), "node_modules", ".bin", "skills");

async function runCommand(command, args, options = {}) {
  const { cwd, env } = options;
  const { spawn } = await import("node:child_process");

  return await new Promise((resolve, reject) => {
    const child = spawn(command, args, {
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
          `${command} ${args.join(" ")} failed with exit code ${code}\nstdout:\n${stdout.trim()}\n\nstderr:\n${stderr.trim()}`,
        ),
      );
    });
  });
}

const cleanups = [];

afterEach(async () => {
  while (cleanups.length > 0) {
    const cleanup = cleanups.pop();
    await cleanup();
  }
});

describe("git-over-http flows", () => {
  it("supports ls-remote and clone without smart RPC POSTs", async () => {
    const fixture = await createPublishedFixtureAssets();
    cleanups.push(fixture.cleanup);

    const server = await startLocalWorkerServer(fixture.assetsDir);
    cleanups.push(server.close);

    const cloneRoot = await mkdtemp(join(tmpdir(), "dispatches-clone-"));
    cleanups.push(() => rm(cloneRoot, { recursive: true, force: true }));
    const clonePath = join(cloneRoot, "repo");

    const lsRemote = await runGit(["ls-remote", server.baseUrl]);
    expect(lsRemote.stdout).toContain("refs/heads/main");
    expect(lsRemote.stdout).toContain("refs/tags/v1.0.0");

    await runGit(["clone", server.baseUrl, clonePath]);

    const headBranch = await runGit([
      "-C",
      clonePath,
      "rev-parse",
      "--abbrev-ref",
      "HEAD",
    ]);
    const latestCommit = await runGit(["-C", clonePath, "log", "-1", "--oneline"]);
    const skillFile = await readFile(
      join(clonePath, "skills", FIXTURE_SKILL_NAME, "SKILL.md"),
      "utf8",
    );

    expect(headBranch.stdout).toBe("main");
    expect(latestCommit.stdout.length).toBeGreaterThan(0);
    expect(skillFile).toContain("name: hello-world");
    expect(server.requests[0]).toMatchObject({
      method: "GET",
      pathname: "/info/refs",
      search: "?service=git-upload-pack",
    });
    expect(
      server.requests.some(
        (request) =>
          request.method === "POST" &&
          (request.pathname === "/git-upload-pack" ||
            request.pathname === "/git-receive-pack"),
      ),
    ).toBe(false);
  });

  it("supports the public skills CLI against the published endpoint", async () => {
    const fixture = await createPublishedFixtureAssets();
    cleanups.push(fixture.cleanup);

    const server = await startLocalWorkerServer(fixture.assetsDir);
    cleanups.push(server.close);

    const projectRoot = await mkdtemp(join(tmpdir(), "dispatches-skills-"));
    cleanups.push(() => rm(projectRoot, { recursive: true, force: true }));

    let listResult;

    try {
      listResult = await runCommand(
        skillsCliPath,
        ["add", server.baseUrl, "--list"],
        { cwd: process.cwd() },
      );
    } catch (error) {
      throw new Error(
        `${error instanceof Error ? error.message : String(error)}\nrequests:\n${JSON.stringify(server.requests, null, 2)}`,
      );
    }
    expect(listResult.stdout).toContain(FIXTURE_ROOT_SKILL_NAME);
    expect(listResult.stdout).toContain(FIXTURE_SKILL_NAME);

    await runCommand(
      skillsCliPath,
      [
        "add",
        server.baseUrl,
        "--agent",
        "codex",
        "--skill",
        FIXTURE_ROOT_SKILL_NAME,
        "--copy",
        "-y",
      ],
      {
        cwd: projectRoot,
      },
    );

    const installedSkill = await readFile(
      join(
        projectRoot,
        ".agents",
        "skills",
        FIXTURE_ROOT_SKILL_NAME,
        "SKILL.md",
      ),
      "utf8",
    );
    const installedReadme = await readFile(
      join(
        projectRoot,
        ".agents",
        "skills",
        FIXTURE_ROOT_SKILL_NAME,
        "README.md",
      ),
      "utf8",
    );

    expect(installedSkill).toContain(`name: ${FIXTURE_ROOT_SKILL_NAME}`);
    expect(installedReadme).toContain("# fixture-skills");
    expect(
      server.requests.some((request) => request.pathname === "/info/refs"),
    ).toBe(false);
    expect(server.requests).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          method: "GET",
          pathname: "/.well-known/agent-skills/index.json",
        }),
        expect.objectContaining({
          method: "GET",
          pathname: `/.well-known/agent-skills/${FIXTURE_ROOT_SKILL_NAME}/SKILL.md`,
        }),
      ]),
    );
  });
});
