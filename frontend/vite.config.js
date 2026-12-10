import {resolve} from "node:path";
import {defineConfig} from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  build: {
    rolldownOptions: {
      input: [resolve(import.meta.dirname, "index.html"), resolve(import.meta.dirname, "docs/index.html")],
    },
  },
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api": {target: process.env.API_ORIGIN || "http://127.0.0.1:8000", changeOrigin: true},
    },
  },
});
