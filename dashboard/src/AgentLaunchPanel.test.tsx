import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AgentLaunchPanel } from "./AgentLaunchPanel";
import type { LaunchStatus } from "./api";
import { stubFetch } from "./test/stubFetch";

const IDLE: LaunchStatus = { state: "idle", message: "", busy: false };

function mockLauncher(status: LaunchStatus = IDLE) {
  const post = vi
    .fn<(body: string) => Response>()
    .mockImplementation(() =>
      Response.json(
        { state: "running", message: "Starting", busy: true },
        { status: 202 },
      ),
    );
  stubFetch((_, init) => {
    if (init?.method !== "POST") return status;
    return post(typeof init.body === "string" ? init.body : "");
  });
  return post;
}

function button(name: string) {
  return screen.getByRole<HTMLButtonElement>("button", { name });
}

async function waitForProvider() {
  const select = screen.getByRole<HTMLSelectElement>("combobox", {
    name: "Model provider",
  });
  await waitFor(() => {
    expect(select.disabled).toBe(false);
  });
  return select;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it.each([
  ["Run next claim", "next"],
  ["Run 5 claims", "five"],
])(
  "asks before starting the %s scope with Anthropic by default",
  async (name, scope) => {
    const post = mockLauncher();
    render(<AgentLaunchPanel hasWaiting />);
    const provider = await waitForProvider();
    expect(provider.value).toBe("anthropic");
    fireEvent.click(button(name));
    expect(
      screen.getByRole("group", { name: "Confirm possible charges" }),
    ).toBeDefined();
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(button("Confirm paid run"));
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith(
        JSON.stringify({ scope, provider: "anthropic", confirm_paid: true }),
      );
    });
  },
);

it("requires confirmation for each paid launch", async () => {
  const post = mockLauncher();
  render(<AgentLaunchPanel hasWaiting />);
  fireEvent.change(await waitForProvider(), {
    target: { value: "openrouter" },
  });
  fireEvent.click(button("Run all claims"));
  expect(
    screen.getByText(/all waiting claims with OpenRouter Paid/),
  ).toBeDefined();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(button("Cancel"));
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(button("Run all claims"));
  fireEvent.click(button("Confirm paid run"));
  await waitFor(() => {
    expect(post).toHaveBeenCalledWith(
      JSON.stringify({
        scope: "all",
        provider: "openrouter",
        confirm_paid: true,
      }),
    );
  });
});

it("shows the API's reason when Ollama cannot be started", async () => {
  const post = mockLauncher();
  post.mockReturnValueOnce(
    Response.json({ detail: "Set OLLAMA_MODEL." }, { status: 422 }),
  );
  render(<AgentLaunchPanel hasWaiting />);
  fireEvent.change(await waitForProvider(), { target: { value: "ollama" } });
  fireEvent.click(button("Run all claims"));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Set OLLAMA_MODEL.",
  );
  expect(post).toHaveBeenCalledWith(
    JSON.stringify({ scope: "all", provider: "ollama", confirm_paid: false }),
  );
});

it("disables launches while a run is active", async () => {
  const post = mockLauncher({ ...IDLE, busy: true });
  render(<AgentLaunchPanel hasWaiting />);
  expect(await screen.findByText("An agent run is active.")).toBeDefined();
  expect(button("Run next claim").disabled).toBe(true);
  expect(button("Run all claims").disabled).toBe(true);
  expect(post).not.toHaveBeenCalled();
});

it("disables all launch buttons when there are no waiting claims", async () => {
  mockLauncher();
  render(<AgentLaunchPanel hasWaiting={false} />);
  await waitForProvider();
  expect(button("Run next claim").disabled).toBe(true);
  expect(button("Run 5 claims").disabled).toBe(true);
  expect(button("Run all claims").disabled).toBe(true);
});
