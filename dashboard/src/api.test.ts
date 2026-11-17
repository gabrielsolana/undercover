import { afterEach, expect, it, vi } from "vitest";
import { ApiError, request } from "./api";
import { claimType, money } from "./format";
import { stubFetch } from "./test/stubFetch";

afterEach(() => {
  vi.unstubAllGlobals();
});

it("gives the backend's reason when it refuses", async () => {
  stubFetch(() => Response.json({ detail: "No claim CLM-9" }, { status: 404 }));
  const refused = request("/api/claims/CLM-9");
  await expect(refused).rejects.toThrow("No claim CLM-9");
  await expect(refused).rejects.toBeInstanceOf(ApiError);
});

it("falls back to the status text when the reason isn't a sentence", async () => {
  stubFetch(() =>
    Response.json(
      { detail: [{ msg: "Field required" }] },
      { status: 422, statusText: "Unprocessable Entity" },
    ),
  );
  await expect(request("/api/x")).rejects.toThrow("Unprocessable Entity");
});

it("formats money and claim types", () => {
  expect(money(1250)).toBe("$1,250.00");
  expect(money(0.5)).toBe("$0.50");
  expect(claimType("emergency_medical")).toBe("Emergency medical");
});
