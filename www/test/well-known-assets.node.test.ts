import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  FIXTURE_ROOT_SKILL_NAME,
  FIXTURE_SKILL_NAME,
  createPublishedFixtureAssets,
} from "./helpers/fixture-repo.mjs";

const cleanups = [];

afterEach(async () => {
  while (cleanups.length > 0) {
    const cleanup = cleanups.pop();
    await cleanup();
  }
});

describe("published well-known skill assets", () => {
  it("writes manifests and skill files for root and nested skills", async () => {
    const fixture = await createPublishedFixtureAssets();
    cleanups.push(fixture.cleanup);

    const agentSkillsIndexPath = join(
      fixture.assetsDir,
      ".well-known",
      "agent-skills",
      "index.json",
    );
    const skillsIndexPath = join(
      fixture.assetsDir,
      ".well-known",
      "skills",
      "index.json",
    );
    const rootSkillPath = join(
      fixture.assetsDir,
      ".well-known",
      "agent-skills",
      FIXTURE_ROOT_SKILL_NAME,
      "SKILL.md",
    );
    const rootReferencePath = join(
      fixture.assetsDir,
      ".well-known",
      "agent-skills",
      FIXTURE_ROOT_SKILL_NAME,
      "references",
      "usage.md",
    );
    const nestedSkillPath = join(
      fixture.assetsDir,
      ".well-known",
      "agent-skills",
      FIXTURE_SKILL_NAME,
      "SKILL.md",
    );

    const [agentIndex, skillsIndex, rootSkill, rootReference, nestedSkill] =
      await Promise.all([
        readFile(agentSkillsIndexPath, "utf8"),
        readFile(skillsIndexPath, "utf8"),
        readFile(rootSkillPath, "utf8"),
        readFile(rootReferencePath, "utf8"),
        readFile(nestedSkillPath, "utf8"),
      ]);

    const parsedIndex = JSON.parse(agentIndex);

    expect(parsedIndex.skills).toEqual([
      {
        name: FIXTURE_ROOT_SKILL_NAME,
        description:
          "Demonstrates publishing a root-level skill over a well-known endpoint.",
        files: ["README.md", "references/usage.md", "SKILL.md"],
      },
      {
        name: FIXTURE_SKILL_NAME,
        description: "Demonstrates a minimal published skill.",
        files: ["examples.md", "SKILL.md"],
      },
    ]);
    expect(skillsIndex).toBe(agentIndex);
    expect(rootSkill).toContain(`name: ${FIXTURE_ROOT_SKILL_NAME}`);
    expect(rootReference).toContain("root-level fixture skill");
    expect(nestedSkill).toContain(`name: ${FIXTURE_SKILL_NAME}`);
  });
});
