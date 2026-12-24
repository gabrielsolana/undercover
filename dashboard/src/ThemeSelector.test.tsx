import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ThemeSelector } from "./ThemeSelector";

const STORAGE_KEY = "undercover-theme";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.removeItem(STORAGE_KEY);
  delete document.documentElement.dataset.theme;
});

function selector() {
  return screen.getByRole<HTMLSelectElement>("combobox", { name: "Theme" });
}

it("starts on System and applies and remembers each selection", () => {
  render(<ThemeSelector />);
  const theme = selector();
  expect(theme.value).toBe("system");
  for (const value of ["light", "dark", "system"]) {
    fireEvent.change(theme, { target: { value } });
    expect(theme.value).toBe(value);
    expect(document.documentElement.dataset.theme).toBe(value);
    expect(localStorage.getItem(STORAGE_KEY)).toBe(value);
  }
});

it("reads a stored theme after a reload", () => {
  localStorage.setItem(STORAGE_KEY, "dark");
  render(<ThemeSelector />);
  expect(selector().value).toBe("dark");
});

it("uses System if the stored preference is unknown", () => {
  localStorage.setItem(STORAGE_KEY, "sepia");
  render(<ThemeSelector />);
  expect(selector().value).toBe("system");
});

it("can change themes without browser storage", () => {
  const unavailable = () => {
    throw new DOMException("Storage unavailable", "SecurityError");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(unavailable);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(unavailable);
  render(<ThemeSelector />);
  expect(selector().value).toBe("system");
  fireEvent.change(selector(), { target: { value: "light" } });
  expect(document.documentElement.dataset.theme).toBe("light");
});
