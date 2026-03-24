import type { AssetBinding } from "./git-http";
import { handleGitRequest } from "./git-http";

export interface Env {
  ASSETS: AssetBinding;
}

export default {
  async fetch(request: Request, env: Env) {
    const gitResponse = await handleGitRequest(request, env.ASSETS);

    if (gitResponse) {
      return gitResponse;
    }

    return env.ASSETS.fetch(request);
  },
};
