import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./index.css";

const container = document.getElementById("root");
if (container === null) {
  throw new Error("index.html has no #root element");
}

createRoot(container).render(
  <StrictMode>
    <main className="flex min-h-screen flex-col items-center justify-center gap-space-2 bg-surface-0 p-space-6 text-text">
      <h1 className="text-page-title">Hello AETHER</h1>
      <p className="text-small text-text-muted">The web UI scaffold. Nothing else is built yet.</p>
    </main>
  </StrictMode>,
);
