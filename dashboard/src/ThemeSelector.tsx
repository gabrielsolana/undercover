import { useState } from "react";
import { parseTheme, readTheme, saveTheme } from "./theme";

export function ThemeSelector() {
  const [theme, setTheme] = useState(readTheme);

  return (
    <label className="theme-control">
      Theme
      <select
        value={theme}
        onChange={(event) => {
          const next = parseTheme(event.currentTarget.value);
          setTheme(next);
          saveTheme(next);
        }}
      >
        <option value="system">System</option>
        <option value="light">Light</option>
        <option value="dark">Dark</option>
      </select>
    </label>
  );
}
