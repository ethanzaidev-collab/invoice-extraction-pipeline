import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  build: { assetsInlineLimit: 0 }, // the page's security policy allows no inline data
  server: { host: "127.0.0.1", proxy: { "/api": "http://127.0.0.1:8230" } },
  test: { environment: "jsdom" },
});
