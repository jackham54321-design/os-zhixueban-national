import { mathTypographyPlugins } from "./mathTypography.mjs";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  publicDir: false,
  plugins: mathTypographyPlugins(),
  build: {
    outDir: "../outputs/20261002-408-ten-year-bank/preview",
    emptyOutDir: false,
    rollupOptions: { input: "exam-review.html" }
  }
});
