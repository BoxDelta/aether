import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Static files only: `npm run build` writes web/dist/, which Core serves (ADR-034).
// There is no Node process at runtime.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
  },
  server: {
    host: "127.0.0.1",
  },
  test: {
    environment: "node",
    css: true,
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
  },
});
