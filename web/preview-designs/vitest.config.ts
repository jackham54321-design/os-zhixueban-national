import { defineConfig } from 'vitest/config';
import vue from '@vitejs/plugin-vue';
export default defineConfig({
  root: decodeURIComponent(new URL('.', import.meta.url).pathname),
  plugins: [vue()],
  test: { environment: 'jsdom', include: ['preview.spec.ts'] },
});
