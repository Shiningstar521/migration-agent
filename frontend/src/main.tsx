import { createRoot } from "react-dom/client";

import "./styles/theme.css";
import "./monaco";
import App from "./App";
import { applyResolvedTheme, readThemePreference, resolveTheme } from "./lib/theme";
import { ThemeProvider } from "./providers/ThemeProvider";

// Apply before paint so a saved dark preference does not flash the light theme.
applyResolvedTheme(resolveTheme(readThemePreference()));

createRoot(document.getElementById("root")!).render(
  <ThemeProvider>
    <App />
  </ThemeProvider>,
);
