import { access, readFile } from "node:fs/promises";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { createPublishedFixtureRepository } from "./helpers/fixture-repo.mjs";
import {
  readPublishedPackNames,
  runGit,
} from "../scripts/lib/publish-git-http-assets.mjs";

const cleanups = [];

afterEach(async () => {
  while (cleanups.length > 0) {
    const cleanup = cleanups.pop();
    await cleanup();
  }
});

describe("published git repository", () => {
  it("creates a packed bare repository with current server-info files", async () => {
    const fixture = await createPublishedFixtureRepository();
    cleanups.push(fixture.cleanup);

    const head = await readFile(join(fixture.bareDir, "HEAD"), "utf8");
    const infoRefs = await readFile(join(fixture.bareDir, "info", "refs"), "utf8");
    const packNames = await readPublishedPackNames(fixture.bareDir);

    expect(head).toBe("ref: refs/heads/main\n");
    expect(infoRefs).toContain("refs/heads/main");
    expect(infoRefs).toContain("refs/tags/v1.0.0");
    expect(infoRefs).not.toContain("refs/heads/codex/www-site");
    expect(packNames.length).toBeGreaterThan(0);

    for (const packName of packNames) {
      await access(join(fixture.bareDir, "objects", "pack", `${packName}.pack`));
      await access(join(fixture.bareDir, "objects", "pack", `${packName}.idx`));
    }

    await runGit(["--git-dir", fixture.bareDir, "fsck", "--full"]);
  });
});
