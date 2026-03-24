export interface AssetBinding {
  fetch(request: Request | string | URL): Promise<Response>;
}

const POST_RPC_PATHS = new Set(["/git-upload-pack", "/git-receive-pack"]);
const TEXT_GIT_PATHS = [
  /^\/HEAD$/,
  /^\/info\/refs$/,
  /^\/objects\/info\/packs$/,
  /^\/packed-refs$/,
  /^\/refs\/.+/,
];
const BINARY_GIT_PATHS = [
  /^\/objects\/[0-9a-f]{2}\/[0-9a-f]{38}$/i,
  /^\/objects\/pack\/pack-[0-9a-f]{40}\.(idx|pack)$/i,
];

function isTextGitPath(pathname: string) {
  return TEXT_GIT_PATHS.some((pattern) => pattern.test(pathname));
}

function isBinaryGitPath(pathname: string) {
  return BINARY_GIT_PATHS.some((pattern) => pattern.test(pathname));
}

export function isGitPath(pathname: string) {
  return (
    POST_RPC_PATHS.has(pathname) ||
    isTextGitPath(pathname) ||
    isBinaryGitPath(pathname)
  );
}

function notFoundResponse() {
  return new Response("Not Found\n", {
    status: 404,
    headers: {
      "content-type": "text/plain; charset=utf-8",
    },
  });
}

function methodNotAllowedResponse(message: string) {
  return new Response(`${message}\n`, {
    status: 405,
    headers: {
      allow: "GET, HEAD",
      "content-type": "text/plain; charset=utf-8",
    },
  });
}

function getGitContentType(pathname: string) {
  if (isTextGitPath(pathname)) {
    return "text/plain; charset=utf-8";
  }

  if (isBinaryGitPath(pathname)) {
    return "application/octet-stream";
  }

  return null;
}

export async function handleGitRequest(request: Request, assets: AssetBinding) {
  const url = new URL(request.url);

  if (!isGitPath(url.pathname)) {
    return null;
  }

  if (POST_RPC_PATHS.has(url.pathname)) {
    if (request.method === "POST") {
      return methodNotAllowedResponse(
        "Read-only dumb HTTP Git mode does not support RPC endpoints.",
      );
    }

    return notFoundResponse();
  }

  if (request.method !== "GET" && request.method !== "HEAD") {
    return methodNotAllowedResponse(
      "Git asset paths only support GET and HEAD requests.",
    );
  }

  if (url.pathname === "/info/refs") {
    const service = url.searchParams.get("service");

    if (service && service !== "git-upload-pack") {
      return notFoundResponse();
    }
  }

  url.search = "";

  const assetResponse = await assets.fetch(new Request(url, request));

  if (!assetResponse.ok && assetResponse.status !== 304) {
    return assetResponse;
  }

  const contentType = getGitContentType(url.pathname);

  if (!contentType) {
    return assetResponse;
  }

  const headers = new Headers(assetResponse.headers);
  headers.set("content-type", contentType);
  headers.set("x-content-type-options", "nosniff");

  return new Response(assetResponse.body, {
    status: assetResponse.status,
    statusText: assetResponse.statusText,
    headers,
  });
}
