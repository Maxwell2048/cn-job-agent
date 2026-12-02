// Light, dark or follow the system. The choice is a per-browser convenience kept in localStorage;
// without storage the page simply follows the system.
import { useState } from "react";

type Theme = "light" | "dark" | "system";
const KEY = "cn-agent-theme";

function read(): Theme {
  try {
    const value = localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system";
  }
}

export function applyStoredTheme() {
  apply(read());
}

function apply(theme: Theme) {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
}

export function ThemeSwitch() {
  const [theme, setTheme] = useState<Theme>(read);
  const choose = (next: Theme) => {
    setTheme(next);
    apply(next);
    try {
      if (next === "system") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, next);
    } catch {
      /* storage unavailable: the choice lasts for this page only */
    }
  };
  return (
    <div className="theme-switch" role="radiogroup" aria-label="界面颜色">
      {([["light", "浅色"], ["dark", "深色"], ["system", "跟随系统"]] as [Theme, string][]).map(([value, text]) => (
        <button key={value} role="radio" aria-checked={theme === value} className={theme === value ? "on" : ""}
                onClick={() => choose(value)}>{text}</button>
      ))}
    </div>
  );
}
