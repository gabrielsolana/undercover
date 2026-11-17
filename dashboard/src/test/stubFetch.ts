import { vi } from "vitest";

/** Replace fetch with replies from `reply`: a Response, or a body sent as JSON. */
export function stubFetch(
  reply: (path: string, init?: RequestInit) => unknown,
) {
  const fetch = vi.fn((path: string, init?: RequestInit) => {
    const body = reply(path, init);
    return Promise.resolve(
      body instanceof Response ? body : Response.json(body),
    );
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
