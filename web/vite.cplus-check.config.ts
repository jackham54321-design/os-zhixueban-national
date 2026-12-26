import { mathTypographyPlugins } from "./mathTypography.mjs";
import { defineConfig } from "vite";

// Local-only fixture transport around the production App and real history router.
export default defineConfig({
  plugins: [...mathTypographyPlugins(), {
    name: "local-cplus-browser-fixtures",
    transformIndexHtml(html, context) {
      if (context.path === "/cplus-check.html") return html;
      return html.replace('/src/main.ts', '/src/test/cplusPreview.ts')
        .replace('<div id="app">', '<div id="fixture-controls"></div><div id="app">');
    }
  }],
  server: { host: "127.0.0.1", port: 4207, strictPort: true }
});
