// NOT part of the dashboard that is deployed. This builds the test harness (test-harness/main.js), which
// mounts REAL dashboard screens against a local stand-in for the API, for the browser tests in
// tests/test_picker_dialog_behaviour.py. `npm run build` never reads this file.
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  root: fileURLToPath(new URL(".", import.meta.url)),
  base: "./",
  plugins: [vue()],
  server: { fs: { allow: ["../.."] } },
  build: { emptyOutDir: true, minify: false, chunkSizeWarningLimit: 10000 },
});
