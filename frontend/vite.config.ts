import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Two entries. "main" is the dashboard. "demo" is the demo bar: built to assets/demo-*.js, and the
// server adds its <script> tag to the page (and serves the file) only when PAALUDAR_DEMO is on.
export default defineConfig({
  base: "/app/",
  plugins: [react()],
  input: {
    main: resolve(import.meta.dirname, "index.html"),
    demo: resolve(import.meta.dirname, "src/demo/main.tsx"),
  },
  build: {
    outDir: resolve(import.meta.dirname, "../src/paaludar/web/app"),
    emptyOutDir: true,
    manifest: true,
    rolldownOptions: {
      output: {
        entryFileNames: (chunk) => (chunk.name === "demo" ? "assets/demo-[hash].js" : "assets/[name]-[hash].js"),
      },
    },
  },
  server: { proxy: { "^/(auth|orders|dashboard|groups|federations|trades)": "http://127.0.0.1:8103" } },
});
