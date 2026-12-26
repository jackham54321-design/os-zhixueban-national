import { mathTypographyPlugins } from "./mathTypography.mjs";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  publicDir: false,
  plugins: mathTypographyPlugins(),
  build: {
    outDir: "../outputs/20261003-408-program-verification/preview",
    emptyOutDir: false,
    rollupOptions: { input: "exam-verification-review.html" }
  }
});
