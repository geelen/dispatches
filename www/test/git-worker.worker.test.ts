import { SELF } from "cloudflare:test";
import { describe, expect, it } from "vitest";

const FIXTURE_ROOT_SKILL_NAME = "fixture-root";
const FIXTURE_SKILL_NAME = "hello-world";

async function responseText(response: Response) {
  return await response.text();
}

describe("git worker endpoint", () => {
  it("still serves the static site root", async () => {
    const response = await SELF.fetch("https://example.com/");
    const body = await responseText(response);

    expect(response.status).toBe(200);
    expect(body).toContain("dispatches fixture");
  });

  it("serves dumb info/refs responses for smart-client probe URLs", async () => {
    const response = await SELF.fetch(
      "https://example.com/info/refs?service=git-upload-pack",
    );
    const body = await responseText(response);

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("text/plain; charset=utf-8");
    expect(body).toContain("refs/heads/main");
    expect(body.startsWith("001e# service=git-upload-pack")).toBe(false);
  });

  it("serves well-known skill manifests and files", async () => {
    const indexResponse = await SELF.fetch(
      "https://example.com/.well-known/agent-skills/index.json",
    );
    const rootSkillResponse = await SELF.fetch(
      `https://example.com/.well-known/agent-skills/${FIXTURE_ROOT_SKILL_NAME}/SKILL.md`,
    );
    const nestedSkillResponse = await SELF.fetch(
      `https://example.com/.well-known/skills/${FIXTURE_SKILL_NAME}/SKILL.md`,
    );

    expect(indexResponse.status).toBe(200);
    expect(indexResponse.headers.get("content-type")).toContain("application/json");
    expect(await responseText(indexResponse)).toContain(FIXTURE_ROOT_SKILL_NAME);
    expect(await responseText(rootSkillResponse)).toContain(
      `name: ${FIXTURE_ROOT_SKILL_NAME}`,
    );
    expect(await responseText(nestedSkillResponse)).toContain(
      `name: ${FIXTURE_SKILL_NAME}`,
    );
  });

  it("serves required git metadata and binaries", async () => {
    const head = await SELF.fetch("https://example.com/HEAD");
    const packs = await SELF.fetch("https://example.com/objects/info/packs");
    const packBody = await responseText(packs);
    const packMatch = packBody.match(/P (pack-[0-9a-f]{40})\.pack/i);

    expect(head.status).toBe(200);
    expect(await responseText(head)).toBe("ref: refs/heads/main\n");
    expect(packs.status).toBe(200);
    expect(packMatch).not.toBeNull();

    const packName = packMatch?.[1];
    const idx = await SELF.fetch(
      `https://example.com/objects/pack/${packName}.idx`,
    );
    const pack = await SELF.fetch(
      `https://example.com/objects/pack/${packName}.pack`,
    );

    expect(idx.status).toBe(200);
    expect(pack.status).toBe(200);
    expect(idx.headers.get("content-type")).toBe("application/octet-stream");
    expect(pack.headers.get("content-type")).toBe("application/octet-stream");
  });

  it("returns non-200 for missing git objects", async () => {
    const response = await SELF.fetch(
      "https://example.com/objects/aa/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    );

    expect(response.status).toBe(404);
  });

  it("rejects unsupported push RPC endpoints", async () => {
    const uploadPack = await SELF.fetch("https://example.com/git-upload-pack", {
      method: "POST",
    });
    const receivePack = await SELF.fetch(
      "https://example.com/info/refs?service=git-receive-pack",
    );

    expect(uploadPack.status).toBe(405);
    expect(receivePack.status).toBe(404);
  });
});
