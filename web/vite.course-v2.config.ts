import { mathTypographyPlugins } from "./mathTypography.mjs";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  publicDir: false,
  plugins: mathTypographyPlugins(),
  build: {
    outDir: "../outputs/20261002-408-course-v2/preview",
    emptyOutDir: false,
    rollupOptions: { input: "course-v2.html" }
  }
});
