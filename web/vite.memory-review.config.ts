import { mathTypographyPlugins } from "./mathTypography.mjs";
import { defineConfig } from "vite";

// Separate static reviewer build: never used by npm run build:production.
export default defineConfig({
  base: "./",
  publicDir: "public",
  plugins: mathTypographyPlugins(),
  build: {
    outDir: "dist-memory-review",
    emptyOutDir: false,
    rollupOptions: { input: "memory-sample.html" }
  }
});
