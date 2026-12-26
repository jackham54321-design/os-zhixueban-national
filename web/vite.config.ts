import { mathTypographyPlugins } from "./mathTypography.mjs";
import { defineConfig } from "vitest/config";
import { publicLearningMetadata } from "./publicLearningMetadata.mjs";

export default defineConfig(({ command }) => ({
  publicDir: command === "serve" ? "public" : false,
  plugins: [...mathTypographyPlugins(), publicLearningMetadata()],
  // Already-open lessons may import their hashed 3D chunks much later.
  build: {
    emptyOutDir: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.endsWith("/three/build/three.core.js")) return "three-core";
          if (id.endsWith("/src/data/finalReviewProblems.json")) return "final-review-data";
        }
      }
    }
  },
  test: {
    environment: "jsdom",
    clearMocks: true,
    restoreMocks: true,
    setupFiles: ["./src/test/setup.ts"]
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/health": "http://localhost:8000"
    }
  }
}));
