import { mkdtemp, readFile, rm } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { afterEach, describe, expect, it } from "vitest";
import {
  FIXTURE_ROOT_SKILL_NAME,
  FIXTURE_SKILL_NAME,
  createPublishedFixtureAssets,
} from "./helpers/fixture-repo.mjs";
import { startLocalAssetServer } from "./helpers/local-asset-server.mjs";

const skillsCliPath = join(process.cwd(), "node_modules", ".bin", "skills");
const cleanups = [];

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

afterEach(async () => {
  while (cleanups.length > 0) {
    const cleanup = cleanups.pop();
    await cleanup();
  }
});

describe("well-known skills flow", () => {
  it("supports the public skills CLI against the published endpoint", async () => {
    const fixture = await createPublishedFixtureAssets();
    cleanups.push(fixture.cleanup);

    const server = await startLocalAssetServer(fixture.assetsDir);
    cleanups.push(server.close);

    const projectRoot = await mkdtemp(join(tmpdir(), "dispatches-skills-"));
    cleanups.push(() => rm(projectRoot, { recursive: true, force: true }));

    const listResult = await runCommand(
      skillsCliPath,
      ["add", server.baseUrl, "--list"],
      { cwd: process.cwd() },
    );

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
