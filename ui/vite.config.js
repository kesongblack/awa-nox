import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import tailwindcss from "@tailwindcss/vite";

// The built files go to ./dist and are served by the Python server (server.py) like any static site.
// In development (`npm run dev`) API calls are forwarded to the running Python server.
export default defineConfig({
  plugins: [vue(), tailwindcss()],
  server: { proxy: { "/api": "http://127.0.0.1:8780" } },
  build: { outDir: "dist", emptyOutDir: true },
});
