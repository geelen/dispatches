import { cloudflareTest } from "@cloudflare/vitest-pool-workers";
import { defineConfig } from "vitest/config";
import { createPublishedFixtureAssets } from "./test/helpers/fixture-repo.mjs";

let preparedAssets;

async function getPreparedAssets() {
  if (!preparedAssets) {
    preparedAssets = createPublishedFixtureAssets();
  }

  return await preparedAssets;
}

export default defineConfig({
  plugins: [
    cloudflareTest(async () => {
      const fixture = await getPreparedAssets();

      return {
        main: "./src/worker.ts",
        wrangler: {
          configPath: "./wrangler.jsonc",
        },
        miniflare: {
          assets: {
            directory: fixture.assetsDir,
            binding: "ASSETS",
          },
        },
      };
    }),
  ],
  test: {
    include: ["test/**/*.worker.test.ts"],
    testTimeout: 120_000,
  },
});
