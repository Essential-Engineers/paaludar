import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Two entries. "main" is the dashboard. "demo" is the demo extras (bar, accounts, call player): built to assets/demo-*.js, and the
// server adds its <script> tag to the page (and serves the file) only when PAALUDAR_DEMO is on.
export default defineConfig({
  base: "/dashboard/",
  plugins: [react({ jsxImportSource: "@words" })],
  resolve: { alias: { "@words": resolve(import.meta.dirname, "src/lang") } }, // src/lang/jsx-runtime.ts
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
  // Everything but the page and its files goes to the API.
  server: {
    proxy: {
      "^/(auth|orders|groups|federations|trades|users|ledger|members|quality|payout-lines|transfers|calls|intake|assignments|fonts|i18n)(/|$)": "http://127.0.0.1:8103",
      "^/dashboard/(federation|leader)": "http://127.0.0.1:8103",
    },
  },
});
