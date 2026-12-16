import { createRoot } from "react-dom/client";

import "./styles/theme.css";
import "./monaco";
import App from "./App";

createRoot(document.getElementById("root")!).render(<App />);
