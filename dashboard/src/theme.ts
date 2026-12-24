export type ThemePreference = "system" | "light" | "dark";

const STORAGE_KEY = "undercover-theme";

export function parseTheme(value: string | null): ThemePreference {
  return value === "light" || value === "dark" ? value : "system";
}

export function readTheme(): ThemePreference {
  try {
    return parseTheme(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return "system";
  }
}

export function applyTheme(theme: ThemePreference) {
  document.documentElement.dataset.theme = theme;
}

export function saveTheme(theme: ThemePreference) {
  applyTheme(theme);
  try {
    window.localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    // The choice still takes effect if browser storage is disabled.
  }
}
