/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const target = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/v1": target, "/healthz": target } },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    globals: true,
  },
});
