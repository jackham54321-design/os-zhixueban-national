import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import { fileURLToPath, URL } from 'node:url';
export default defineConfig({root:fileURLToPath(new URL('.',import.meta.url)),base:'./',plugins:[vue()],server:{host:'127.0.0.1',port:4196,strictPort:true},build:{outDir:fileURLToPath(new URL('../../outputs/20261014-frontend-mvp/dist',import.meta.url)),emptyOutDir:false}});
