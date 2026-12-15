import { createRoot } from "react-dom/client";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import "antd/dist/reset.css";

import "./monaco";
import "./styles/tokens.css";
import "./styles/global.css";
import App from "./App";
import { themeConfig } from "./theme";

const MONACO_TEARDOWN_MESSAGES = new Set([
  "AbstractContextKeyService has been disposed",
  "TextModel got disposed before DiffEditorWidget model got reset",
]);

window.addEventListener("error", (event) => {
  const message =
    event.error instanceof Error
      ? event.error.message.split("\n")[0].trim()
      : event.message.split("\n")[0].trim();
  if (MONACO_TEARDOWN_MESSAGES.has(message)) {
    // Monaco's standalone diff editor can emit late menu/text-model callbacks
    // after its React wrapper unmounts; the editor is already gone.
    event.preventDefault();
  }
});

// @monaco-editor/react disposes text models eagerly; StrictMode's double effect
// cycle in development triggers Monaco disposal errors on route changes.
createRoot(document.getElementById("root")!).render(
  <ConfigProvider locale={zhCN} theme={themeConfig}>
    <App />
  </ConfigProvider>,
);
