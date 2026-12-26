import { defineConfig } from "vite";
import { mathTypographyPlugins } from "./mathTypography.mjs";
import { coachPreview } from "./scripts/coach-preview.mjs";

// Loopback-only browser comparison. Both versions run the actual app with the
// same synthetic course transport. Neither version proxies to a real backend.
export default defineConfig(({ mode }) => {
  const enhanced = mode === "studio";
  return {
    define: {
      "import.meta.env.VITE_OS_MOTION_STUDIO": JSON.stringify(String(enhanced)),
      "import.meta.env.VITE_GLOBAL_COURSE_AGENT": '"true"',
      "import.meta.env.VITE_TEACHER_FINAL_PROGRESS": '"true"',
      "import.meta.env.VITE_API_PREFIX": '""'
    },
    cacheDir: "node_modules/.vite-motion-" + mode,
    server: { host: "127.0.0.1", port: enhanced ? 4391 : 4390, strictPort: true },
    plugins: [...mathTypographyPlugins(), {
      name: "motion-review-fixture",
      configureServer: enhanced ? coachPreview : undefined,
      transformIndexHtml(html) {
        return html.replace("/src/main.ts", "/src/test/motionPreview.ts")
          .replace("</head>", '<link rel="icon" href="/src/assets/home-chip.svg"></head>');
      }
    }]
  };
});
