import { type APIRequestContext, expect } from "@playwright/test";

// The stand-in for the agent's service, which the tests' backend calls.
export const AGENT_STAND_IN = "http://127.0.0.1:8003";

// Stands in for the agent by sending to the API through the dashboard's proxy.
async function send(
  request: APIRequestContext,
  method: "POST" | "PUT",
  path: string,
  data: object,
) {
  const response = await request.fetch(path, { method, data });
  await expect(response).toBeOK();
  return response;
}

export const post = (request: APIRequestContext, path: string, data: object) =>
  send(request, "POST", path, data);

export const put = (request: APIRequestContext, path: string, data: object) =>
  send(request, "PUT", path, data);
