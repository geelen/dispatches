import { createServer } from "node:http";
import { Readable } from "node:stream";
import worker from "../../src/worker";
import { createStaticAssetBinding } from "./static-assets-binding.mjs";

function toRequestUrl(port, requestPath) {
  return `http://127.0.0.1:${port}${requestPath}`;
}

async function toWebRequest(nodeRequest, port) {
  const bodyChunks = [];

  for await (const chunk of nodeRequest) {
    bodyChunks.push(chunk);
  }

  const headers = new Headers();

  for (const [key, value] of Object.entries(nodeRequest.headers)) {
    if (Array.isArray(value)) {
      for (const entry of value) {
        headers.append(key, entry);
      }
      continue;
    }

    if (typeof value === "string") {
      headers.set(key, value);
    }
  }

  const body = bodyChunks.length > 0 ? Buffer.concat(bodyChunks) : undefined;

  return new Request(toRequestUrl(port, nodeRequest.url ?? "/"), {
    method: nodeRequest.method,
    headers,
    body,
    duplex: "half",
  });
}

export async function startLocalWorkerServer(assetsDir) {
  const assets = createStaticAssetBinding(assetsDir);
  const requests = [];

  const server = createServer(async (nodeRequest, nodeResponse) => {
    const address = server.address();

    if (!address || typeof address === "string") {
      nodeResponse.statusCode = 500;
      nodeResponse.end("Server address unavailable");
      return;
    }

    const webRequest = await toWebRequest(nodeRequest, address.port);
    const url = new URL(webRequest.url);
    requests.push({
      method: webRequest.method,
      pathname: url.pathname,
      search: url.search,
    });

    const response = await worker.fetch(webRequest, {
      ASSETS: assets,
    });

    nodeResponse.statusCode = response.status;
    nodeResponse.statusMessage = response.statusText;

    response.headers.forEach((value, key) => {
      nodeResponse.setHeader(key, value);
    });

    if (!response.body) {
      nodeResponse.end();
      return;
    }

    Readable.fromWeb(response.body).pipe(nodeResponse);
  });

  await new Promise((resolve) => {
    server.listen(0, "127.0.0.1", resolve);
  });

  const address = server.address();

  if (!address || typeof address === "string") {
    throw new Error("Server address unavailable after listen().");
  }

  return {
    baseUrl: `http://127.0.0.1:${address.port}`,
    requests,
    async close() {
      await new Promise((resolve, reject) => {
        server.close((error) => {
          if (error) {
            reject(error);
            return;
          }

          resolve();
        });
      });
    },
  };
}
