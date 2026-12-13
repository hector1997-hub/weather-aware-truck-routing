import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  build: {
    rollupOptions: {
      // maplibre-gl is ~1.1 MB minified by itself: keep it in its own long-cached chunk.
      output: { manualChunks: { maplibre: ["maplibre-gl"] } },
    },
    chunkSizeWarningLimit: 1200,
  },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
