import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// In development `npm run dev` forwards /api to the gateway (docker compose, port 8000).
// In production nginx does the same, with the gateway address read at container start.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000", // development only; never baked into the image
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
  },
});
