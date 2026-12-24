import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { applyTheme, readTheme } from "./theme";
import "./styles.css";

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element");

applyTheme(readTheme());

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
