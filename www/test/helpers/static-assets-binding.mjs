import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";

const CONTENT_TYPES = new Map([
  [".css", "text/css; charset=utf-8"],
  [".html", "text/html; charset=utf-8"],
  [".ico", "image/x-icon"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".md", "text/markdown; charset=utf-8"],
  [".svg", "image/svg+xml"],
  [".yaml", "application/yaml; charset=utf-8"],
  [".yml", "application/yaml; charset=utf-8"],
]);

function notFoundResponse() {
  return new Response("Not Found\n", {
    status: 404,
    headers: {
      "content-type": "text/plain; charset=utf-8",
    },
  });
}

function resolveAssetPath(root, pathname) {
  const requestedPath = pathname === "/" ? "/index.html" : pathname;
  const normalizedPath = normalize(requestedPath).replace(/^(\.\.(\/|\\|$))+/, "");

  return join(root, normalizedPath);
}

function getContentType(pathname) {
  return CONTENT_TYPES.get(extname(pathname)) ?? "application/octet-stream";
}

export function createStaticAssetBinding(root) {
  return {
    async fetch(request) {
      const url = new URL(request.url);
      const assetPath = resolveAssetPath(root, url.pathname);

      try {
        const body = await readFile(assetPath);

        return new Response(request.method === "HEAD" ? null : body, {
          status: 200,
          headers: {
            "content-type": getContentType(url.pathname),
          },
        });
      } catch (error) {
        if (
          error &&
          typeof error === "object" &&
          "code" in error &&
          error.code === "ENOENT"
        ) {
          return notFoundResponse();
        }

        throw error;
      }
    },
  };
}
