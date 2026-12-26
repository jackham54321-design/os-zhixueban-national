import { mathTypographyPlugins } from "./mathTypography.mjs";
import { defineConfig } from "vite";

// Production App and router, backed by the isolated local teaching database.
export default defineConfig({
  plugins: mathTypographyPlugins(),
  server: {
    host: "127.0.0.1", port: 4208, strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8016", "/health": "http://127.0.0.1:8016" }
  }
});
